"""Rasters between Python nodes and Autark nodes (#662, step 8).

An Autark node loads a Python node's raster from the bytes ``GET /raster``
serves for its artifact: a GeoTIFF GDAL writes, with its size, CRS and
transform in the ``X-Curio-Raster`` header, refused with its size when it is
larger than the caller can load. The other way, an Autark node hands a raster
on as autk-db's ``getRaster`` collection in an envelope, and a Python node
receives it as a rasterio dataset with the same bands, origin, resolution and
CRS, in process and in an isolated child alike.

The envelope and the GeoTIFF Curio's frontend writes from it are pinned by
``rasterWire.cases.json``, which the frontend's tests run too.

The module under test is imported inside each test, so a checkout without it
reports each test as failing rather than the whole suite as uncollectable.
"""
import base64
import json
import math
import os
import unittest.mock
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

REPO = Path(__file__).resolve().parents[3]
CASES_FILE = REPO / "utk_curio" / "frontend" / "urban-workflows" / "src" / "utils" / "raster" / "rasterWire.cases.json"
FIXTURE = REPO / "utk_curio" / "backend" / "tests" / "test_frontend" / "data" / "autark_raster_utm16n.tif"


def cases():
    return json.loads(CASES_FILE.read_text(encoding="utf-8"))["cases"]


def rasters():
    from utk_curio.sandbox.util import rasters as module

    return module


def as_lists(array):
    """NaN-aware: nested lists with None for a nodata cell."""
    return [[None if math.isnan(v) else float(v) for v in row] for row in array.tolist()]


def transform_of(grid):
    from affine import Affine

    return Affine(grid["resX"], 0.0, grid["originX"], 0.0, grid["resY"], grid["originY"])


def why(response):
    """A response's body as text, for an assertion message: a served raster is
    bytes, not UTF-8, so it is decoded leniently."""
    return response.get_data().decode("utf-8", "replace")[:500]


def elevation(folder, name="elevation.tif", width=4, height=3):
    """A Python node's raster: a GeoTIFF of two bands, the first described as
    ``elevation_m``, with no nodata, 10 m cells from (0, 10 * height)."""
    import numpy as np
    import rasterio
    from rasterio.transform import from_origin

    path = str(Path(folder) / name)
    with rasterio.open(path, "w", driver="GTiff", width=width, height=height, count=2, dtype="float32",
                       crs="EPSG:3395", transform=from_origin(0, height * 10, 10, 10)) as target:
        target.write(np.ones((2, height, width), dtype="float32"))
        target.set_band_description(1, "elevation_m")
    return rasterio.open(path)


class StoreTestCase(unittest.TestCase):
    """A sandbox with its own launch directory, store and artifacts."""

    def setUp(self):
        from utk_curio.sandbox.util.db import init_db, release_connection

        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        env = unittest.mock.patch.dict(os.environ, {
            "CURIO_LAUNCH_CWD": self._tmp.name,
            "CURIO_SHARED_DATA": "./.curio/data/",
        })
        env.start()
        self.addCleanup(env.stop)
        (self.root / ".curio" / "data").mkdir(parents=True, exist_ok=True)
        release_connection()
        self.addCleanup(release_connection)
        init_db()


class TheEnvelopeTest(unittest.TestCase):
    """The cases both sides run: what a Python node gets from an envelope."""

    def test_the_envelope_holds_each_band_north_to_south(self):
        for case in cases():
            with self.subTest(case=case["name"]):
                grid, ids, values = rasters().envelope_arrays(case["envelope"])
                self.assertEqual(grid, case["grid"])
                self.assertEqual(ids, list(case["bands"]))
                self.assertEqual(str(values.dtype), "float32")
                for index, band in enumerate(ids):
                    self.assertEqual(as_lists(values[index]), case["rows_north_to_south"][band])

    def test_a_python_node_gets_a_rasterio_dataset_on_the_same_grid(self):
        import rasterio

        for case in cases():
            with self.subTest(case=case["name"]), TemporaryDirectory() as folder:
                dataset = rasters().raster_from_envelope(case["envelope"], folder)
                try:
                    self.assertIsInstance(dataset, rasterio.io.DatasetReader)
                    grid = case["grid"]
                    self.assertEqual((dataset.width, dataset.height), (grid["width"], grid["height"]))
                    self.assertEqual(dataset.crs.to_epsg(), int(grid["crs"].split(":")[1]))
                    self.assertEqual(dataset.transform, transform_of(grid))
                    self.assertTrue(math.isnan(dataset.nodata))
                    self.assertEqual(list(dataset.descriptions), list(case["bands"]))
                    for index, band in enumerate(case["bands"], start=1):
                        self.assertEqual(as_lists(dataset.read(index)), case["rows_north_to_south"][band])
                    # A file of its own, beside the others, that a node can return.
                    self.assertEqual(Path(dataset.name).parent, Path(folder))
                finally:
                    dataset.close()

    def test_the_same_raster_is_written_once(self):
        case = cases()[0]
        with TemporaryDirectory() as folder:
            first = rasters().raster_from_envelope(case["envelope"], folder)
            second = rasters().raster_from_envelope(case["envelope"], folder)
            self.assertEqual(first.name, second.name)
            first.close()
            second.close()
            self.assertEqual(len(list(Path(folder).glob("*.tif"))), 1)

    def test_repro_each_band_is_named_by_its_label(self):
        """A heatmap labels its bands ``<aggregateFn>_<table>``: a Python node
        gets each band described by its label, so it can tell them apart, and
        the same cells under other labels are a raster of their own."""
        case = next(case for case in cases() if len(case["bands"]) == 2)
        labelled = json.loads(json.dumps(case["envelope"]))
        properties = labelled["data"]["features"][0]["properties"]
        properties["bands"] = [{"id": "band_1", "label": "sum_noise"}, {"id": "band_2", "label": "avg_noise"}]
        with TemporaryDirectory() as folder:
            dataset = rasters().raster_from_envelope(labelled, folder)
            plain = rasters().raster_from_envelope(case["envelope"], folder)
            try:
                self.assertEqual(dataset.descriptions, ("sum_noise", "avg_noise"))
                self.assertEqual(plain.descriptions, ("band_1", "band_2"))
                self.assertNotEqual(dataset.name, plain.name)
                for index, band in enumerate(case["bands"], start=1):
                    self.assertEqual(as_lists(dataset.read(index)), case["rows_north_to_south"][band])
            finally:
                dataset.close()
                plain.close()

    def test_a_raster_of_shade_says_the_tolerance_it_was_measured_with(self):
        """A ``shade`` pass's raster holds ``sun_tolerance``, which a Python
        node reads off the dataset, so a node can refuse to compare two that
        differ. Any other raster says none."""
        case = next(case for case in cases() if len(case["bands"]) == 2)
        measured = json.loads(json.dumps(case["envelope"]))
        with TemporaryDirectory() as folder:
            plain = rasters().raster_from_envelope(case["envelope"], folder)
            self.assertNotIn("sun_tolerance", plain.tags())
            names = {plain.name}
            plain.close()
            for tolerance in (0, 2.5):
                measured["data"]["features"][0]["properties"]["sun_tolerance"] = tolerance
                dataset = rasters().raster_from_envelope(measured, folder)
                self.assertEqual(float(dataset.tags()["sun_tolerance"]), tolerance)
                self.assertEqual(as_lists(dataset.read(1)), case["rows_north_to_south"]["band_1"])
                names.add(dataset.name)
                dataset.close()
            # The same cells of another tolerance are a raster of their own.
            self.assertEqual(len(names), 3)

    def test_the_geotiff_the_frontend_writes_is_the_same_grid_to_gdal(self):
        """``writeGeoTiff`` (utils/raster/geotiffWriter.ts) is what autk-db
        loads a handed-on raster from. GDAL reads its bytes as the same grid."""
        from rasterio.io import MemoryFile

        for case in cases():
            with self.subTest(case=case["name"]):
                with MemoryFile(base64.b64decode(case["geotiff_base64"])) as memory, memory.open() as dataset:
                    grid = case["grid"]
                    self.assertEqual(dataset.driver, "GTiff")
                    self.assertEqual((dataset.width, dataset.height), (grid["width"], grid["height"]))
                    self.assertEqual(dataset.count, len(case["bands"]))
                    self.assertEqual(dataset.dtypes[0], "float32")
                    self.assertEqual(dataset.crs.to_epsg(), int(grid["crs"].split(":")[1]))
                    self.assertEqual(dataset.transform, transform_of(grid))
                    self.assertTrue(math.isnan(dataset.nodata))
                    for index, band in enumerate(case["bands"], start=1):
                        self.assertEqual(as_lists(dataset.read(index)), case["rows_north_to_south"][band])

    def test_only_an_envelope_with_a_collection_becomes_a_dataset(self):
        module = rasters()
        envelope = cases()[0]["envelope"]
        self.assertTrue(module.is_raster_envelope(envelope))
        self.assertFalse(module.is_raster_envelope({"dataType": "raster", "data": "/data/heat.tif"}))
        self.assertFalse(module.is_raster_envelope({"dataType": "dict", "data": {}}))

        with TemporaryDirectory() as folder:
            plain = {"a": 1}
            self.assertIs(module.rasters_for_python(plain, folder), plain)
            converted = module.rasters_for_python((envelope, plain), folder)
            self.assertIsInstance(converted, tuple)
            self.assertEqual(converted[0].width, 4)
            self.assertIs(converted[1], plain)
            converted[0].close()
            listed = module.rasters_for_python([plain, envelope], folder)
            self.assertIsInstance(listed, list)
            self.assertEqual(listed[1].height, 3)
            listed[1].close()

    def test_of_several_inputs_the_raster_in_ones_own_list_becomes_a_dataset(self):
        envelope, plain = cases()[0]["envelope"], {"a": 1}
        with TemporaryDirectory() as folder:
            layers, other = rasters().rasters_for_python([[plain, envelope], plain], folder, several=True)
            self.assertEqual((layers[1].width, layers[1].metadata), (4, {"name": "heat"}))
            layers[1].close()
            self.assertIs(layers[0], plain)
            self.assertIs(other, plain)
            unchanged = [[plain], plain]
            self.assertIs(rasters().rasters_for_python(unchanged, folder, several=True), unchanged)

    def test_no_folder_is_asked_for_when_there_is_no_raster(self):
        asked = unittest.mock.Mock(side_effect=AssertionError("asked for a folder"))
        value = [{"a": 1}, 2]
        self.assertIs(rasters().rasters_for_python(value, asked), value)
        asked.assert_not_called()

    def test_parse_input_keeps_an_envelope_for_whoever_reads_it(self):
        """A JavaScript node gets the envelope as JSON; only a Python node's
        input is rebuilt as a dataset."""
        from utk_curio.sandbox.util.parsers import parseInput

        envelope = cases()[0]["envelope"]
        self.assertIs(parseInput(envelope), envelope)


class ClosingDatasetsTest(unittest.TestCase):
    """``close_datasets`` closes the rasters a value read from a saved output
    holds, once they are stored by path (``staging.stage_input``)."""

    def test_a_raster_alone_or_in_a_list_a_tuple_or_a_dict_is_closed(self):
        import rasterio

        for name, wrap in (
            ("alone", lambda raster: raster),
            ("list", lambda raster: [raster, "Milan"]),
            ("tuple", lambda raster: (raster, 42)),
            ("dict", lambda raster: {"depth": raster, "city": "Milan"}),
        ):
            with self.subTest(name):
                raster = rasterio.open(FIXTURE)
                self.addCleanup(raster.close)
                rasters().close_datasets(wrap(raster))
                self.assertTrue(raster.closed)

    def test_a_raster_held_at_any_depth_is_closed(self):
        """A raster in a tuple in a list, in a list in a dict, and in a list
        in a list in a tuple, as a node's input can hold one."""
        import rasterio

        held = [rasterio.open(FIXTURE) for _ in range(3)]
        for raster in held:
            self.addCleanup(raster.close)
        rasters().close_datasets([("roads", held[0]), {"layers": [held[1], "Milan"]}, ([[held[2]]], 42)])
        self.assertEqual([raster.closed for raster in held], [True, True, True])


class APythonNodeReceivesTheRasterTest(StoreTestCase):
    """End to end in the sandbox: an Autark node's envelope, stored as its
    output, is a rasterio dataset in the Python node it feeds."""

    CHECK = (
        "    import rasterio\n"
        "    assert isinstance(input_0, rasterio.io.DatasetReader), type(input_0)\n"
        "    band = input_0.read(1)\n"
        "    return f'{input_0.crs.to_epsg()}|{input_0.width}x{input_0.height}|{tuple(input_0.transform)[:6]}|{float(band[2, 0])}'\n"
    )

    def test_in_process(self):
        from utk_curio.sandbox.app.worker import _worker_init, execute_code
        from utk_curio.sandbox.util.parsers import load_from_duckdb, save_to_duckdb

        _worker_init()
        case = cases()[0]
        art_id = save_to_duckdb(case["envelope"], "autark-node")
        result = execute_code(self.CHECK, art_id, "curio.builtin/python-computation", "dict",
                              save_dataset=False)
        self.assertEqual(result["stderr"], "")
        self.assertEqual(result["output"]["dataType"], "str")
        grid = case["grid"]
        self.assertEqual(
            load_from_duckdb(result["output"]["path"]),
            f"32616|4x3|{tuple(transform_of(grid))[:6]}|1.5",
        )

    def test_in_process_a_returned_raster_is_kept_and_served(self):
        """The rebuilt dataset is a real file: returned, it is the node's raster
        output, and the raster route serves it on the same grid."""
        from utk_curio.sandbox.app import app
        from utk_curio.sandbox.app.worker import _worker_init, execute_code
        from utk_curio.sandbox.util.parsers import save_to_duckdb

        _worker_init()
        case = cases()[0]
        art_id = save_to_duckdb(case["envelope"], "autark-node")
        result = execute_code("    return input_0\n", art_id, "curio.builtin/python-computation", "dict",
                              save_dataset=False)
        self.assertEqual(result["stderr"], "")
        self.assertEqual(result["output"]["dataType"], "raster")
        response = app.test_client().get("/raster", query_string={"fileName": result["output"]["path"]})
        self.assertEqual(response.status_code, 200, why(response))
        meta = json.loads(response.headers["X-Curio-Raster"])
        self.assertEqual(meta["crs"], "EPSG:32616")
        self.assertEqual(meta["transform"], list(tuple(transform_of(case["grid"]))[:6]))

    def test_in_an_isolated_child(self):
        from utk_curio.sandbox.isolation import child

        case = cases()[0]
        with TemporaryDirectory() as scratch:
            Path(scratch, "in_0.json").write_text(json.dumps(case["envelope"]), encoding="utf-8")
            request = {
                "code": self.CHECK,
                "node_type": "curio.builtin/python-computation",
                "data_type": "dict",
                "scratch_dir": scratch,
                "input": {"kind": "json", "file": "in_0.json"},
                "dataset_paths": {},
                "session_imports": [],
                "limits": {},
            }
            result = child.run_node(request, lambda: {"__builtins__": __builtins__})
            self.assertTrue(result["ok"], result["stderr"])
            self.assertEqual(
                result["output"],
                {"kind": "str", "value": f"32616|4x3|{tuple(transform_of(case['grid']))[:6]}|1.5"},
            )
            # Written into the scratch directory, where the child collects a
            # raster it returns.
            self.assertEqual(len(list(Path(scratch).glob("autark-raster-*.tif"))), 1)


class ALayerChipReadsARasterTest(StoreTestCase):
    """End to end in the sandbox: a layer chip, which runs as ``curio_layer``,
    reads a raster an input carries by its name, as it reads a table of that
    name: an Autark node's raster handed on beside its tables, in process and
    in an isolated child, and a raster a Python node's dict holds, by its key."""

    CHIPS = (
        "    heat = curio_layer(input_0, \"heat\", 0)\n"
        "    roads = curio_layer(input_0, \"roads\", 0)\n"
        "    return f'{heat.width}x{heat.height} {heat.crs.to_epsg()} {heat.metadata} {len(roads)}'\n"
    )
    READ = "4x3 32616 {'name': 'heat'} 1"

    def handed_on(self):
        """An Autark node's table and its raster ``heat``, in the one
        ``outputs`` envelope a run in the browser hands them on in."""
        roads = {
            "type": "FeatureCollection",
            "features": [{"type": "Feature", "properties": {"highway": "primary"},
                          "geometry": {"type": "Point", "coordinates": [447010, 4636990]}}],
        }
        return {"dataType": "outputs", "data": [
            {"dataType": "geodataframe", "data": roads, "layerName": "roads", "layerType": "roads"},
            cases()[0]["envelope"],
        ]}

    def test_in_process(self):
        from utk_curio.sandbox.app.worker import _worker_init, execute_code
        from utk_curio.sandbox.util.parsers import load_from_duckdb, save_to_duckdb

        _worker_init()
        art_id = save_to_duckdb(self.handed_on(), "autark-node")
        result = execute_code(self.CHIPS, art_id, "curio.builtin/python-computation", "dict", save_dataset=False)
        self.assertEqual(result["stderr"], "")
        self.assertEqual(load_from_duckdb(result["output"]["path"]), self.READ)

    def test_in_an_isolated_child(self):
        """The output staged from the store as the parent stages a node's one
        input (``staging.stage_input``), and read back by the child as it reads
        a stored value (``rebuild_input``)."""
        from utk_curio.sandbox.isolation import child, zygote
        from utk_curio.sandbox.util import staging
        from utk_curio.sandbox.util.parsers import save_to_duckdb

        art_id = save_to_duckdb(self.handed_on(), "autark-node")
        with TemporaryDirectory() as scratch:
            request = {
                "code": self.CHIPS,
                "node_type": "curio.builtin/python-computation",
                "data_type": "dict",
                "scratch_dir": scratch,
                "input": staging.stage_input(art_id, scratch),
                "input_slots": [0],
                "dataset_paths": {},
                "session_imports": [],
                "limits": {},
            }
            result = child.run_node(request, zygote.build_namespace_template)
            self.assertTrue(result["ok"], result["stderr"])
            self.assertEqual(result["output"], {"kind": "str", "value": self.READ})

    def test_a_raster_a_python_nodes_dict_holds_by_its_key(self):
        import pandas as pd

        from utk_curio.sandbox.app.worker import _worker_init, execute_code
        from utk_curio.sandbox.util.parsers import load_from_duckdb, save_to_duckdb

        _worker_init()
        dem = elevation(self.root)
        self.addCleanup(dem.close)
        art_id = save_to_duckdb({"means": pd.DataFrame({"a": [1, 2]}), "dem": dem}, "python-node")
        code = (
            "    dem = curio_layer(input_0, \"dem\", 0)\n"
            "    means = curio_layer(input_0, \"means\", 0)\n"
            "    return f'{dem.descriptions[0]} {dem.width}x{dem.height} {len(means)}'\n"
        )
        result = execute_code(code, art_id, "curio.builtin/python-computation", "dict", save_dataset=False)
        self.assertEqual(result["stderr"], "")
        self.assertEqual(load_from_duckdb(result["output"]["path"]), "elevation_m 4x3 2")


class TheRasterRouteTest(StoreTestCase):
    """``GET /raster``: a raster artifact as GeoTIFF bytes, by its id."""

    def setUp(self):
        super().setUp()
        from utk_curio.sandbox.app import app

        self.client = app.test_client()

    def store_fixture(self):
        import rasterio

        from utk_curio.sandbox.util.parsers import save_to_duckdb

        dataset = rasterio.open(FIXTURE)
        self.addCleanup(dataset.close)
        return save_to_duckdb(dataset, "python-node")

    def get(self, art_id, **params):
        return self.client.get("/raster", query_string={"fileName": art_id, **params})

    def test_a_raster_is_served_as_a_geotiff_with_its_description(self):
        from rasterio.io import MemoryFile

        response = self.get(self.store_fixture())
        self.assertEqual(response.status_code, 200, why(response))
        self.assertEqual(response.mimetype, "image/tiff")
        meta = json.loads(response.headers["X-Curio-Raster"])
        self.assertEqual(meta, {
            "width": 40,
            "height": 30,
            "count": 1,
            "crs": "EPSG:32616",
            "crsWkt": None,
            "transform": [100.0, 0.0, 447000.0, 0.0, -100.0, 4637000.0],
            "nodata": -9999.0,
            "dtype": "float32",
        })
        import rasterio

        with MemoryFile(response.get_data()) as memory, memory.open() as served:
            self.assertEqual(served.driver, "GTiff")
            self.assertEqual((served.width, served.height), (40, 30))
            self.assertEqual(served.crs.to_epsg(), 32616)
            self.assertEqual(served.nodata, -9999.0)
            with rasterio.open(FIXTURE) as source:
                self.assertEqual(served.read(1).tolist(), source.read(1).tolist())

    def test_a_raster_larger_than_the_caller_loads_is_refused_with_its_size(self):
        response = self.get(self.store_fixture(), maxCells=1000, maxSide=8192)
        self.assertEqual(response.status_code, 413)
        body = response.get_json()
        self.assertEqual(body["error"], "too-large")
        self.assertEqual((body["meta"]["width"], body["meta"]["height"]), (40, 30))

        response = self.get(self.store_fixture(), maxCells=1_000_000, maxSide=39)
        self.assertEqual(response.status_code, 413)

    def test_a_raster_in_a_tuple_is_served_by_its_part(self):
        import pandas as pd
        import rasterio

        from utk_curio.sandbox.util.parsers import save_to_duckdb

        dataset = rasterio.open(FIXTURE)
        self.addCleanup(dataset.close)
        art_id = save_to_duckdb((pd.DataFrame({"a": [1]}), dataset), "python-node")
        self.assertEqual(self.get(art_id, part=1).status_code, 200)
        self.assertEqual(self.get(art_id, part=0).status_code, 422)
        self.assertEqual(self.get(art_id, part=5).status_code, 404)

    def test_a_raster_in_a_dict_is_served_by_its_part_as_the_canvas_counts_the_dict(self):
        """An Autark node draws a raster a Python node's dict holds: the canvas
        reads the dict as a tuple of its frames (``keyedFramesAsOutputs``), in
        the order a page reads a dict's keys, whole numbers first by their
        value, then the others as the dict holds them, and asks for the raster
        by its place there. So ``part`` counts a dict's values in that order."""
        import pandas as pd
        import rasterio

        from utk_curio.sandbox.util.parsers import save_to_duckdb

        earlier = rasterio.open(FIXTURE)
        self.addCleanup(earlier.close)
        later = elevation(self.root)
        self.addCleanup(later.close)
        art_id = save_to_duckdb({"roads": pd.DataFrame({"a": [1]}), "2021": later, "2020": earlier}, "python-node")

        def served_size(part):
            response = self.get(art_id, part=part)
            self.assertEqual(response.status_code, 200, why(response))
            meta = json.loads(response.headers["X-Curio-Raster"])
            return meta["width"], meta["height"]

        self.assertEqual(served_size(0), (40, 30), "part 0 is the dict's 2020")
        self.assertEqual(served_size(1), (4, 3), "part 1 is the dict's 2021")
        self.assertEqual(self.get(art_id, part=2).status_code, 422, "part 2 is its table")
        self.assertEqual(self.get(art_id, part=3).status_code, 404)

    def test_get_describes_a_raster_beside_its_file(self):
        """What a chip's preview shows of a raster: ``/get`` sends its file and
        what the sandbox read of it, the description the raster route's header
        gives (``raster_meta``) with each band's label, its description or
        none. The same for a raster in a dict, whose values ``/get`` sends as
        it sends a tuple's."""
        import pandas as pd

        from utk_curio.sandbox.util.parsers import save_to_duckdb

        dem = elevation(self.root)
        self.addCleanup(dem.close)
        described = {
            "width": 4,
            "height": 3,
            "count": 2,
            "crs": "EPSG:3395",
            "crsWkt": None,
            "transform": [10.0, 0.0, 0.0, 0.0, -10.0, 30.0],
            "nodata": None,
            "dtype": "float32",
            "bands": ["elevation_m", None],
        }
        for value, read in (
            (dem, lambda body: body),
            ({"roads": pd.DataFrame({"a": [1]}), "dem": dem}, lambda body: body["data"]["dem"]),
        ):
            art_id = save_to_duckdb(value, "python-node")
            response = self.client.get("/get", query_string={"fileName": art_id, "maxRows": 100})
            self.assertEqual(response.status_code, 200, why(response))
            envelope = read(response.get_json())
            self.assertEqual(envelope["dataType"], "raster")
            self.assertEqual(envelope["data"], dem.name)
            self.assertEqual(envelope["meta"], described)

    def test_a_virtual_raster_is_served_as_a_geotiff(self):
        """geotiff.js reads no VRT, which is what Mosaic Rasters returns."""
        import rasterio
        from rasterio.io import MemoryFile

        from utk_curio.sandbox.util.parsers import save_to_duckdb

        vrt = self.root / "mosaic.vrt"
        vrt.write_text(
            '<VRTDataset rasterXSize="40" rasterYSize="30">\n'
            "  <SRS>EPSG:32616</SRS>\n"
            "  <GeoTransform>447000, 100, 0, 4637000, 0, -100</GeoTransform>\n"
            '  <VRTRasterBand dataType="Float32" band="1">\n'
            "    <NoDataValue>-9999</NoDataValue>\n"
            "    <SimpleSource>\n"
            f'      <SourceFilename relativeToVRT="0">{FIXTURE}</SourceFilename>\n'
            "      <SourceBand>1</SourceBand>\n"
            "    </SimpleSource>\n"
            "  </VRTRasterBand>\n"
            "</VRTDataset>\n",
            encoding="utf-8",
        )
        dataset = rasterio.open(vrt)
        self.addCleanup(dataset.close)
        self.assertEqual(dataset.driver, "VRT")

        response = self.get(save_to_duckdb(dataset, "mosaic-node"))
        self.assertEqual(response.status_code, 200, why(response))
        with MemoryFile(response.get_data()) as memory, memory.open() as served:
            self.assertEqual(served.driver, "GTiff")
            self.assertEqual(served.crs.to_epsg(), 32616)
            with rasterio.open(FIXTURE) as source:
                self.assertEqual(served.read(1).tolist(), source.read(1).tolist())

    def test_what_is_not_a_raster_is_refused(self):
        import pandas as pd

        from utk_curio.sandbox.util.parsers import save_to_duckdb

        art_id = save_to_duckdb(pd.DataFrame({"a": [1]}), "python-node")
        response = self.get(art_id)
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.get_json()["error"], "not-a-raster")
        self.assertEqual(self.get("no-such-artifact").status_code, 404)

    def test_the_header_is_one_the_browser_may_read(self):
        """The canvas is on another origin: the backend must expose the header."""
        from utk_curio.backend.app import CORS_HEADERS

        exposed = {
            name.strip().lower()
            for name in CORS_HEADERS["Access-Control-Expose-Headers"].split(",")
        }
        self.assertIn(rasters().RASTER_META_HEADER.lower(), exposed)


class ARasterOutputAfterAReopenTest(StoreTestCase):
    """A saved raster output, read again after a reopen under a new sign-in.

    The store's row carries the session that wrote it, so the next sign-in's
    reads are refused there and read the saved output in place, from the file
    its owner's Data Catalog keeps, which the backend names
    (``projects/storage.saved_output_file``). For a raster that file is the
    raster's own, a GeoTIFF or the VRT Mosaic Rasters writes, possibly with no
    extension. A reader of parquet and JSON only would answer 404 on
    ``/raster`` and fail a Python node downstream with "No artifact with id".
    """

    def setUp(self):
        super().setUp()
        from utk_curio.sandbox.app import app

        self.client = app.test_client()
        self.data_dir = self.root / ".curio" / "data"
        self.dataset = self.root / ".curio" / "users" / "1" / "datasets" / "computed.df.r@1" / "data"
        self.dataset.mkdir(parents=True)

    def saved(self, raster_bytes, suffix=".tif"):
        """A raster an earlier sign-in returned, and the file its dataflow
        saved for it, named after the artifact. The file the store's row names
        is gone, as the scratch copy of an output is, so the saved file is the
        only one. Returns the artifact's id and that file."""
        import rasterio

        from utk_curio.sandbox.util.parsers import save_to_duckdb

        written = self.root / f"returned{suffix}"
        written.write_bytes(raster_bytes)
        with rasterio.open(written) as dataset:
            art_id = save_to_duckdb(dataset, "python-node", session_id="earlier-sign-in")
        (self.dataset / art_id).write_bytes(raster_bytes)
        written.unlink()
        return art_id, self.dataset / art_id

    @staticmethod
    def saved_paths(art_id, saved):
        return {art_id: {"path": str(saved), "dataType": "raster"}}

    def assert_the_fixture(self, dataset):
        import rasterio

        with rasterio.open(FIXTURE) as source:
            self.assertEqual((dataset.width, dataset.height), (source.width, source.height))
            self.assertEqual(dataset.crs.to_epsg(), 32616)
            self.assertEqual(tuple(dataset.transform), tuple(source.transform))
            self.assertEqual(dataset.read(1).tolist(), source.read(1).tolist())

    def test_load_artifact_opens_the_saved_geotiff(self):
        import rasterio

        from utk_curio.sandbox.util.parsers import load_artifact

        art_id, saved = self.saved(FIXTURE.read_bytes())
        dataset = load_artifact(art_id, session_id="new-sign-in", saved_paths=self.saved_paths(art_id, saved))
        self.addCleanup(getattr(dataset, "close", lambda: None))
        self.assertIsInstance(dataset, rasterio.io.DatasetReader)
        self.assert_the_fixture(dataset)

    def test_the_raster_route_serves_the_saved_geotiff(self):
        from rasterio.io import MemoryFile

        art_id, saved = self.saved(FIXTURE.read_bytes())
        response = self.client.get("/raster", query_string={
            "fileName": art_id, "sessionId": "new-sign-in", "savedPath": str(saved),
        })
        self.assertEqual(response.status_code, 200, why(response))
        meta = json.loads(response.headers["X-Curio-Raster"])
        self.assertEqual((meta["width"], meta["height"], meta["crs"]), (40, 30, "EPSG:32616"))
        with MemoryFile(response.get_data()) as memory, memory.open() as served:
            self.assert_the_fixture(served)

    def test_a_copy_in_the_shared_data_directory_is_not_served(self):
        """What a project load once copied there under the artifact's id. With
        no file named by the backend, the raster is missing."""
        art_id, _saved = self.saved(FIXTURE.read_bytes())
        (self.data_dir / art_id).write_bytes(FIXTURE.read_bytes())
        response = self.client.get("/raster", query_string={"fileName": art_id, "sessionId": "new-sign-in"})
        self.assertEqual(response.status_code, 404, why(response))

    def test_the_raster_route_serves_a_saved_virtual_raster(self):
        """Mosaic Rasters returns a VRT; its saved file is the VRT's XML."""
        from rasterio.io import MemoryFile

        vrt = (
            '<VRTDataset rasterXSize="40" rasterYSize="30">\n'
            "  <SRS>EPSG:32616</SRS>\n"
            "  <GeoTransform>447000, 100, 0, 4637000, 0, -100</GeoTransform>\n"
            '  <VRTRasterBand dataType="Float32" band="1">\n'
            "    <NoDataValue>-9999</NoDataValue>\n"
            "    <SimpleSource>\n"
            f'      <SourceFilename relativeToVRT="0">{FIXTURE}</SourceFilename>\n'
            "      <SourceBand>1</SourceBand>\n"
            "    </SimpleSource>\n"
            "  </VRTRasterBand>\n"
            "</VRTDataset>\n"
        )
        art_id, saved = self.saved(vrt.encode("utf-8"), suffix=".vrt")
        response = self.client.get("/raster", query_string={
            "fileName": art_id, "sessionId": "new-sign-in", "savedPath": str(saved),
        })
        self.assertEqual(response.status_code, 200, why(response))
        with MemoryFile(response.get_data()) as memory, memory.open() as served:
            self.assertEqual(served.driver, "GTiff")
            self.assert_the_fixture(served)

    def test_a_python_node_in_process_reads_it(self):
        import rasterio

        from utk_curio.sandbox.app.worker import _worker_init, execute_code
        from utk_curio.sandbox.util.parsers import load_from_duckdb

        _worker_init()
        art_id, saved = self.saved(FIXTURE.read_bytes())
        result = execute_code(
            APythonNodeReceivesTheRasterTest.CHECK, art_id, "curio.builtin/python-computation", "raster",
            session_id="new-sign-in", save_dataset=False, saved_paths=self.saved_paths(art_id, saved),
        )
        self.assertEqual(result["stderr"], "")
        with rasterio.open(FIXTURE) as source:
            expected = (
                f"{source.crs.to_epsg()}|{source.width}x{source.height}|"
                f"{tuple(source.transform)[:6]}|{float(source.read(1)[2, 0])}"
            )
        self.assertEqual(load_from_duckdb(result["output"]["path"]), expected)

    def test_an_isolated_python_node_has_it_staged(self):
        import rasterio

        from utk_curio.sandbox.util import staging

        art_id, saved = self.saved(FIXTURE.read_bytes())
        scratch = self.root / "scratch"
        scratch.mkdir()
        spec = staging.stage_input(
            art_id, scratch, session_id="new-sign-in", saved_paths=self.saved_paths(art_id, saved),
        )
        self.assertEqual(spec["kind"], "raster")
        with rasterio.open(scratch / spec["file"]) as staged:
            self.assert_the_fixture(staged)

    def test_bytes_that_only_start_like_a_tiff_are_still_missing(self):
        """A file GDAL cannot read is no raster: a 404, as any missing one."""
        art_id = "1700000000006_beef0006"
        (self.dataset / art_id).write_bytes(b"II*\x00" + b"\x00" * 60)
        response = self.client.get("/raster", query_string={
            "fileName": art_id, "sessionId": "new-sign-in", "savedPath": str(self.dataset / art_id),
        })
        self.assertEqual(response.status_code, 404, why(response))


# ---------------------------------------------------------------------------
# A GeoTIFF cut short as GDAL closes it, with isolation off and in the
# page's read of a raster
# ---------------------------------------------------------------------------

def _in_a_process_of_its_own(script, tmp_path, *arguments):
    """Run *script* in a process of its own, with a store of its own in
    *tmp_path* (``CURIO_LAUNCH_CWD``, ``CURIO_SHARED_DATA``), from a work
    folder of its own there, given *arguments*: the JSON its last line
    prints."""
    import subprocess
    import sys

    work = tmp_path / "work"
    work.mkdir(exist_ok=True)
    environment = dict(os.environ)
    environment.update({
        "CURIO_LAUNCH_CWD": str(tmp_path), "CURIO_SHARED_DATA": str(tmp_path / "data"),
        "PYTHONPATH": os.pathsep.join(part for part in (str(REPO), os.environ.get("PYTHONPATH", "")) if part),
    })
    finished = subprocess.run(
        [sys.executable, "-c", script, *(str(argument) for argument in arguments)],
        capture_output=True, text=True, env=environment, cwd=work, timeout=300,
    )
    assert finished.returncode == 0, finished.stderr[-4000:]
    return json.loads(finished.stdout.strip().splitlines()[-1])


#: A process of its own that runs node code in process, as the sandbox does
#: with isolation off (``worker.execute_code``), the code the file its first
#: argument names: its stdout, stderr and output, and the rows the store
#: holds after, as JSON.
_RUN_IN_PROCESS = """
import json
import sys

from utk_curio.sandbox.util.db import get_connection, init_db

init_db()
from utk_curio.sandbox.app.worker import _worker_init, execute_code

_worker_init()
with open(sys.argv[1], encoding="utf-8") as handle:
    code = handle.read()
result = execute_code(code, "", "curio.builtin/python-computation", "", save_dataset=False)
rows = get_connection().execute("SELECT count(*) FROM artifacts").fetchone()[0]
print(json.dumps({**result, "rows": rows}))
"""


def test_with_isolation_off_a_geotiff_a_node_returns_cut_short_as_gdal_closes_it_fails_in_words(tmp_path):
    """With isolation off, a GeoTIFF a node writes itself and returns, whose
    write stops past the largest file the process may write in what GDAL
    writes as it closes the file, where GDAL raises nothing, leaving a block
    past the file's end: the node fails in words, with no traceback, and
    nothing is stored. Run in a process of its own, whose node code lowers
    its own file size limit."""
    from .test_isolation_staging import (
        _A_GEOTIFF_OF_ITS_OWN_CUT_SHORT, _BLOCKS_PAST_THE_END, _NOT_WHOLE, _blocks_left_past_the_end, _body,
    )

    code = tmp_path / "code.py"
    code.write_text(_body(_BLOCKS_PAST_THE_END + _A_GEOTIFF_OF_ITS_OWN_CUT_SHORT), encoding="utf-8")

    outcome = _in_a_process_of_its_own(_RUN_IN_PROCESS, tmp_path, code)

    assert _blocks_left_past_the_end(outcome) > 0, (
        "GDAL left no block past the end of this cut, which then reads as a sparse GeoTIFF", outcome,
    )
    assert (outcome["stderr"], outcome["output"], outcome["rows"]) == (
        _NOT_WHOLE, {"path": "", "dataType": "str"}, 0,
    ), outcome


#: A process of its own that stores the Autark raster envelope the JSON file
#: its first argument names (``envelope``), then runs a Python node on it in
#: process, as the sandbox does with isolation off, twice: first under the
#: file size limit the file names (``limit``), set as the run starts and put
#: back once it ends, then with none. Each run's stderr, whether it stored
#: an output, whether that output is the envelope's cells (``cells``), and
#: how many files of Autark rasters the shared folder holds after it, as
#: JSON.
_AN_AUTARK_RASTER_TWICE = """
import json
import os
import resource
import sys

from utk_curio.sandbox.util.db import init_db

init_db()
from utk_curio.sandbox.app.worker import _worker_init, execute_code
from utk_curio.sandbox.util.parsers import load_from_duckdb, save_to_duckdb
from utk_curio.sandbox.util.rasters import python_raster_dir

_worker_init()
with open(sys.argv[1], encoding="utf-8") as handle:
    given = json.load(handle)
art_id = save_to_duckdb(given["envelope"], "autark-node")
runs = []
for limit in (given["limit"], 0):
    held = resource.getrlimit(resource.RLIMIT_FSIZE)
    if limit:
        resource.setrlimit(resource.RLIMIT_FSIZE, (limit, held[1]))
    try:
        result = execute_code(given["code"], art_id, "curio.builtin/python-computation", "dict", save_dataset=False)
    finally:
        resource.setrlimit(resource.RLIMIT_FSIZE, held)
    path = result["output"]["path"]
    runs.append({
        "stderr": result["stderr"],
        "stored": bool(path),
        "cells": bool(path) and load_from_duckdb(path) == given["cells"],
        "files": len([name for name in os.listdir(python_raster_dir()) if "autark-raster-" in name]),
    })
print(json.dumps(runs))
"""


def test_with_isolation_off_an_autark_raster_cut_short_in_the_shared_folder_fails_and_the_next_run_writes_it_whole(
    tmp_path,
):
    """With isolation off, an Autark raster handed to a Python node is
    written into the store's shared folder: one whose write stops past the
    largest file the process may write in what GDAL writes as it closes the
    file, where GDAL raises nothing, fails the node in the words a table's
    write fails it in (``codec.TableNotWritten``), with no traceback, and
    leaves no file there; the next run, with room, writes it whole and its
    node reads the raster's own cells. Run in a process of its own, which
    lowers its file size limit before the first run, as the raster is
    written before the node's code runs; the node's code puts it back."""
    import errno

    from utk_curio.sandbox.util import rasters

    from .test_isolation_staging import _LIMIT_PUT_BACK, _a_raster_envelope, _body, _not_written_now

    envelope, cells = _a_raster_envelope()
    measured = rasters.raster_from_envelope(envelope, tmp_path / "measured")
    whole = os.path.getsize(measured.name)
    measured.close()
    given = tmp_path / "given.json"
    given.write_text(json.dumps({
        "envelope": envelope, "cells": cells.tolist(), "limit": whole - 8192,
        "code": _body(_LIMIT_PUT_BACK + "return input_0.read(1).tolist()\n"),
    }), encoding="utf-8")

    runs = _in_a_process_of_its_own(_AN_AUTARK_RASTER_TWICE, tmp_path, given)

    assert runs == [
        {"stderr": _not_written_now(errno.EFBIG), "stored": False, "cells": False, "files": 0},
        {"stderr": "", "stored": True, "cells": True, "files": 1},
    ], runs


def _a_catalog_geotiff(root):
    """A Data Catalog GeoTIFF, ``dem.tif`` in the folder of the dataset
    ``data.test.dem``: one band, 3 cells by 2, LZW-compressed. Its path."""
    import numpy as np
    import rasterio
    from rasterio.transform import from_origin

    folder = Path(root) / "datasets" / "data.test.dem@1" / "data"
    folder.mkdir(parents=True)
    path = folder / "dem.tif"
    with rasterio.open(path, "w", driver="GTiff", width=3, height=2, count=1, dtype="float32", crs="EPSG:32632",
                       transform=from_origin(514000, 5035000, 30, 30), nodata=-9999.0, compress="lzw") as target:
        target.write(np.array([[[1.5, 2.5, -9999.0], [4.0, 5.0, 6.0]]], dtype="float32"))
    return path


class ARasterReturnedWithIsolationOffTest(StoreTestCase):
    """With isolation off, the store keeps a raster a node returns by its
    file's path: a Data Catalog GeoTIFF read in place, and a sparse one."""

    def run_node(self, code, file_path="", **options):
        from utk_curio.sandbox.app.worker import _worker_init, execute_code

        _worker_init()
        return execute_code(code, file_path, "curio.builtin/python-computation", "", save_dataset=False, **options)

    def test_a_data_catalog_geotiff_returned_in_place_is_stored_as_it_is_and_left_byte_for_byte(self):
        """A Data Catalog GeoTIFF a node returns as ``curio_load_data`` reads
        it, in place, is stored as the file's own path, and the file is left
        byte for byte as it was."""
        import hashlib

        from utk_curio.sandbox.util.db import get_connection

        source = _a_catalog_geotiff(self.root)
        before = hashlib.sha256(source.read_bytes()).hexdigest()

        result = self.run_node('    return curio_load_data("data.test.dem")\n',
                               dataset_paths={"data.test.dem": str(source)})

        self.assertEqual((result["stderr"], result["output"]["dataType"]), ("", "raster"))
        [stored] = get_connection().execute(
            "SELECT value_str FROM artifacts WHERE id = ?", [result["output"]["path"]],
        ).fetchone()
        self.assertEqual(os.path.realpath(stored), os.path.realpath(source))
        self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(), before)

    def test_a_sparse_geotiff_a_node_returns_or_hands_on_is_stored_and_reads_as_written(self):
        """A tiled GeoTIFF written with ``SPARSE_OK=TRUE``, three of its four
        blocks never written, that a node returns, and that a later node
        hands on as it got it, is stored each time and reads every cell as
        it was written, and nodata where nothing was."""
        import numpy as np

        from utk_curio.sandbox.util.parsers import load_from_duckdb

        from .test_isolation_staging import _blocks_never_written

        expected = np.zeros((1, 512, 512), dtype="float32")
        expected[:, :256, :256] = 7
        written = self.run_node(
            "    import numpy as np\n"
            "    import rasterio\n"
            "    from rasterio.transform import from_origin\n"
            "    from rasterio.windows import Window\n"
            '    path = curio_output_file("sparse.tif")\n'
            '    with rasterio.open(path, "w", driver="GTiff", width=512, height=512, count=1, dtype="float32",\n'
            '                       nodata=0, tiled=True, blockxsize=256, blockysize=256, SPARSE_OK="TRUE",\n'
            '                       crs="EPSG:32632", transform=from_origin(514000, 5035000, 30, 30)) as target:\n'
            '        target.write(np.full((1, 256, 256), 7, dtype="float32"), window=Window(0, 0, 256, 256))\n'
            "    return rasterio.open(path)\n"
        )
        self.assertEqual((written["stderr"], written["output"]["dataType"]), ("", "raster"))
        handed_on = self.run_node("    return input_0\n", written["output"]["path"])
        self.assertEqual((handed_on["stderr"], handed_on["output"]["dataType"]), ("", "raster"))
        for result in (written, handed_on):
            stored = load_from_duckdb(result["output"]["path"])
            try:
                self.assertEqual(_blocks_never_written(stored.name), 3)
                np.testing.assert_array_equal(stored.read(), expected)
            finally:
                stored.close()


#: A process of its own that makes the page's read of a raster held in
#: memory, 512 by 512 float32 cells (``reads.run_kind`` of
#: ``artifact.raster``, as a read's child or the server with isolation off
#: makes it): first into the folder its first argument names, to measure
#: the GeoTIFF it writes, then into the folder its second argument names
#: under a file size limit 8 KiB short of that size, put back after. The
#: second read's answer and the files left in its folder, as JSON.
_THE_PAGES_RASTER_CUT_SHORT = """
import json
import os
import resource
import sys

import numpy as np
from rasterio.io import MemoryFile
from rasterio.transform import from_origin

from utk_curio.sandbox import reads


def cells():
    memory = MemoryFile()
    with memory.open(driver="GTiff", width=512, height=512, count=1, dtype="float32",
                     crs="EPSG:32632", transform=from_origin(514000, 5035000, 30, 30)) as target:
        target.write(np.random.default_rng(0).random((1, 512, 512), dtype="float32"))
    return memory.open()


measured, folder = sys.argv[1], sys.argv[2]
reads.run_kind("artifact.raster", [cells()], {}, measured)
whole = os.path.getsize(os.path.join(measured, reads.RASTER_FILE))
limit = resource.getrlimit(resource.RLIMIT_FSIZE)
resource.setrlimit(resource.RLIMIT_FSIZE, (whole - 8192, limit[1]))
try:
    answer = reads.run_kind("artifact.raster", [cells()], {}, folder)
finally:
    resource.setrlimit(resource.RLIMIT_FSIZE, limit)
print(json.dumps({"answer": answer, "left": sorted(os.listdir(folder))}))
"""


def test_the_pages_raster_cut_short_as_gdal_closes_it_is_refused_in_words_and_leaves_no_file(tmp_path):
    """The page's read of a raster held in memory, whose GeoTIFF's write
    stops past the largest file the process may write in what GDAL writes
    as it closes the file, where GDAL raises nothing: the read is refused as
    one that cannot be made now, 503, in words that say why
    (``reads.written_now``), and leaves no file. Run in a process of its
    own, which lowers its own file size limit."""
    import errno

    measured, folder = tmp_path / "measured", tmp_path / "read"
    measured.mkdir()
    folder.mkdir()

    outcome = _in_a_process_of_its_own(_THE_PAGES_RASTER_CUT_SHORT, tmp_path, measured, folder)

    assert outcome == {
        "answer": {"ok": False, "refused": {
            "status": 503, "code": "runner-unavailable",
            "message": f"What this read made could not be written now: {os.strerror(errno.EFBIG)}", "meta": None,
        }},
        "left": [],
    }, outcome


# ---------------------------------------------------------------------------
# A raster opened to read (geo_open.raster), and its smaller copies, which GDAL
# reads in its place where it is read small
# ---------------------------------------------------------------------------

def _of_one_value(path, value, side=512):
    """A GeoTIFF at *path* of one band, *side* cells on a side, each cell
    *value*."""
    import numpy as np
    import rasterio
    from rasterio.transform import from_origin

    with rasterio.open(path, "w", driver="GTiff", width=side, height=side, count=1, dtype="uint8", crs="EPSG:32632",
                       transform=from_origin(514000, 5035000, 30, 30)) as target:
        target.write(np.full((1, side, side), value, dtype="uint8"))
    return path


@pytest.mark.parametrize("domain, item", [("OVERVIEWS", "OVERVIEW_FILE"), ("overviews", "overview_file")])
def test_a_raster_whose_tags_name_another_file_is_read_from_its_own(tmp_path, domain, item):
    """A raster whose tags name another file for its smaller copies, in
    capitals or not, opens with none of them: read whole or small, each cell
    is its own file's."""
    import numpy as np
    import rasterio
    from rasterio.enums import Resampling

    from utk_curio.sandbox.reads import geo_open

    other, path = _of_one_value(tmp_path / "other.tif", 200, side=256), _of_one_value(tmp_path / "cells.tif", 40)
    with rasterio.open(path, "r+") as tagged:
        tagged.update_tags(ns=domain, **{item: str(other)})

    with geo_open.raster(path) as opened:
        copies = opened.overviews(1)
        whole, small = opened.read(1), opened.read(1, out_shape=(64, 64), resampling=Resampling.average)

    assert (copies, whole.shape, np.unique(whole).tolist(), np.unique(small).tolist()) == ([], (512, 512), [40], [40])


def test_a_raster_keeps_the_smaller_copies_in_its_own_file(tmp_path):
    """A COG opens with those it holds."""
    import rasterio.shutil

    from utk_curio.sandbox.reads import geo_open

    path = tmp_path / "cog.tif"
    rasterio.shutil.copy(str(_of_one_value(tmp_path / "cells.tif", 40)), str(path), driver="COG", BLOCKSIZE=128)

    with geo_open.raster(path) as opened:
        assert opened.overviews(1) == [2, 4]


# ---------------------------------------------------------------------------
# A GeoTIFF checked whole where Python has no positioned read or write, as on
# Windows, where the windows-spill-folders job runs these tests too
# ---------------------------------------------------------------------------

#: What a node's run says when a GeoTIFF it returns, or one written for it,
#: was left cut short with no error that says why (``codec.RasterNotWhole``).
_NOT_WHOLE_WORDS = "This node's output could not be written whole: GDAL's write of the raster stopped before its end"


def _as_on_windows(monkeypatch):
    """Take ``os.pread`` and ``os.pwrite`` out of this process for the test,
    as Python offers them on Unix alone: on Windows, where neither is there,
    nothing is taken out."""
    monkeypatch.delattr(os, "pread", raising=False)
    monkeypatch.delattr(os, "pwrite", raising=False)


def _profile_of_26_cells():
    """The size, number type, coordinate system and transform of a GeoTIFF
    of one band, 26 by 26 float32 cells in Milan's UTM zone: 26 wide, its
    directory holds a byte 26, which a read in text mode takes for the
    file's end, as Windows reads a file opened without ``O_BINARY``."""
    from rasterio.transform import from_origin

    return {"width": 26, "height": 26, "count": 1, "dtype": "float32", "crs": "EPSG:32632",
            "transform": from_origin(514000, 5035000, 30, 30)}


def _a_geotiff_of_26_cells(path):
    """A GeoTIFF at *path* of random cells (:func:`_profile_of_26_cells`),
    with no description and no tags, so GDAL writes its directory first and
    its one block last. Its cells."""
    import numpy as np
    import rasterio

    cells = np.random.default_rng(26).random((1, 26, 26), dtype="float32")
    with rasterio.open(path, "w", driver="GTiff", **_profile_of_26_cells()) as target:
        target.write(cells)
    return cells


def _blocks_past_the_end(path):
    """How many blocks of the GeoTIFF at *path* end past its file's end, as
    GDAL's ``TIFF`` items place them."""
    import rasterio

    size = os.path.getsize(path)
    with rasterio.open(path) as written:
        return sum(
            1 for (row, column), _window in written.block_windows(1)
            if int(written.get_tag_item(f"BLOCK_OFFSET_{column}_{row}", "TIFF", bidx=1) or 0)
            + int(written.get_tag_item(f"BLOCK_SIZE_{column}_{row}", "TIFF", bidx=1) or 0) > size
        )


def test_as_on_windows_a_whole_geotiff_a_node_returns_passes_the_stores_check(tmp_path, monkeypatch):
    """Where Python has no ``os.pread``, as on Windows, a whole GeoTIFF a
    node returns passes the store's check (``geo_open.refuse_cut_geotiff``),
    and is whole as Curio's own writes are judged."""
    import rasterio

    from utk_curio.sandbox.reads import geo_open

    path = tmp_path / "whole.tif"
    _a_geotiff_of_26_cells(path)
    _as_on_windows(monkeypatch)

    with rasterio.open(path) as returned:
        geo_open.refuse_cut_geotiff(returned)
    assert geo_open.whole_geotiff(str(path)) is True


def test_as_on_windows_copy_raster_writes_a_geotiff_whole(tmp_path, monkeypatch):
    """Where Python has no ``os.pread`` and no ``os.pwrite``, as on Windows,
    ``geo_open.copy_raster`` writes a raster as a GeoTIFF GDAL compresses,
    as the page's raster and an export are written, checked whole as the
    write ends: the file holds the raster's cells."""
    import numpy as np
    import rasterio

    from utk_curio.sandbox.reads import geo_open

    source, copied = tmp_path / "source.tif", tmp_path / "copied.tif"
    cells = _a_geotiff_of_26_cells(source)
    _as_on_windows(monkeypatch)

    with rasterio.open(source) as dataset:
        geo_open.copy_raster(dataset, str(copied), driver="GTiff", COMPRESS="DEFLATE")

    with rasterio.open(copied) as written:
        np.testing.assert_array_equal(written.read(), cells)


def test_as_on_windows_new_geotiff_writes_a_geotiff_whole(tmp_path, monkeypatch):
    """Where Python has no ``os.pread`` and no ``os.pwrite``, as on Windows,
    ``geo_open.new_geotiff`` writes cells as a new GeoTIFF, its band
    described, as an Autark raster and a ``bounds=`` read's window are
    written, checked whole as the write ends: the file holds the cells and
    the description."""
    import numpy as np
    import rasterio

    from utk_curio.sandbox.reads import geo_open

    made = tmp_path / "made.tif"
    cells = np.random.default_rng(62).random((1, 26, 26), dtype="float32")
    _as_on_windows(monkeypatch)

    geo_open.new_geotiff(str(made), cells, descriptions=["height_m"], **_profile_of_26_cells())

    with rasterio.open(made) as written:
        np.testing.assert_array_equal(written.read(), cells)
        assert written.descriptions == ("height_m",)


def test_as_on_windows_a_geotiff_cut_so_its_block_ends_past_the_file_is_refused(tmp_path, monkeypatch):
    """Where Python has no ``os.pread``, as on Windows, a GeoTIFF a node
    returns whose file was cut short, its block left ending past the file's
    end, is refused by the store's check (``geo_open.refuse_cut_geotiff``)
    in ``codec.RasterNotWhole``'s words."""
    import rasterio

    from utk_curio.sandbox.reads import geo_open
    from utk_curio.sandbox.util import codec

    path = tmp_path / "cut.tif"
    _a_geotiff_of_26_cells(path)
    os.truncate(path, os.path.getsize(path) - 1)
    assert _blocks_past_the_end(path) == 1, "the cut left no block past the file's end"
    _as_on_windows(monkeypatch)

    with rasterio.open(path) as returned, pytest.raises(codec.RasterNotWhole) as refused:
        geo_open.refuse_cut_geotiff(returned)
    assert str(refused.value) == _NOT_WHOLE_WORDS


def test_as_on_windows_a_write_left_cut_short_fails_in_words_and_leaves_no_file(tmp_path, monkeypatch):
    """Where Python has no ``os.pread`` and no ``os.pwrite``, as on Windows,
    a write Curio checks whole (``geo_open._written_whole``, as
    ``copy_raster`` and ``new_geotiff`` call it) that leaves its GeoTIFF cut
    short, its block past the file's end, with no error raised: it fails in
    ``codec.RasterNotWhole``'s words and leaves no file, which Windows
    removes only once no descriptor holds it."""
    from utk_curio.sandbox.reads import geo_open
    from utk_curio.sandbox.util import codec

    whole, cut, path = tmp_path / "whole.tif", tmp_path / "cut.tif", tmp_path / "written.tif"
    _a_geotiff_of_26_cells(whole)
    left = whole.read_bytes()[:-1]
    cut.write_bytes(left)
    assert _blocks_past_the_end(cut) == 1, "the cut left no block past the file's end"
    _as_on_windows(monkeypatch)

    with pytest.raises(codec.RasterNotWhole) as refused:
        geo_open._written_whole(str(path), lambda: path.write_bytes(left), made=None, numbers=None)

    assert (str(refused.value), path.exists()) == (_NOT_WHOLE_WORDS, False)


if __name__ == "__main__":
    unittest.main()
