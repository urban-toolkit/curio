"""``/artifacts/wraps`` names what a persisted wrapper names.

A run whose input is a stored ``{'dataType': 'outputs', 'data': [refs]}``
wrapper reads each output it names too (``worker._expand_outputs_wrapper``),
from the store, or, once the row is gone, from the saved output's own file
(``parsers.load_artifact``). The backend asks for those names before it
decides the run's session and the sessions it names for the run's inputs
(``backend/app/execution/node_exec``).

A wrapper an Autark node stored can also hold a Python node's raster, which
names the output it was read from and its part there. The backend asks for
those, under the session it reads the wrapper by, before a dashboard's map is
given one (``backend/app/projects/handed_on_rasters.py``).
"""

import json
import os
import unittest.mock
from pathlib import Path
from tempfile import TemporaryDirectory

import pandas as pd

from utk_curio.sandbox.app import app
from utk_curio.sandbox.util.db import init_db, release_connection
from utk_curio.sandbox.util.parsers import save_to_duckdb

A, B = "1700000000000_aaaaaaaa", "1700000000000_bbbbbbbb"
WRAPPER = {"dataType": "outputs", "data": [
    {"path": A, "dataType": "dataframe"},
    B,
    {"dataType": "geodataframe", "data": {"type": "FeatureCollection", "features": []}},
    {"path": A, "dataType": "dataframe"},
]}


def raster(output=None, **said):
    """A Python node's raster as an Autark node hands it on: the path of its
    file, and the output it was read from, *output*, when it names one, with
    what else it says."""
    named = {} if output is None else {"artifact": output}
    return {"dataType": "raster", "data": ".curio/data/artifacts/photo.tif", "layerName": "input_1", **named, **said}


class ArtifactsWrapsTestCase(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        env = unittest.mock.patch.dict(os.environ, {
            "CURIO_LAUNCH_CWD": self._tmp.name,
            "CURIO_SHARED_DATA": "./.curio/data/",
            # The read of a large wrapper is made in this process.
            "CURIO_ISOLATION": "off",
        })
        env.start()
        self.addCleanup(env.stop)
        (Path(self._tmp.name) / ".curio" / "data").mkdir(parents=True, exist_ok=True)
        release_connection()
        self.addCleanup(release_connection)
        init_db()

    def asked(self, art_id, session=None, **params):
        headers = {} if session is None else {"X-Curio-Session": session}
        response = self.client.get(
            "/artifacts/wraps", query_string={"fileName": art_id, **params}, headers=headers,
        )
        self.assertEqual(response.status_code, 200, response.data)
        return response.get_json()

    def wraps(self, art_id, **params):
        return self.asked(art_id, **params)["wraps"]

    def saved_file(self, value):
        path = Path(self._tmp.name) / "saved.json"
        path.write_text(json.dumps(value), encoding="utf-8")
        return str(path)

    def test_a_wrapper_names_the_outputs_it_holds_and_no_inline_value(self):
        wrapper = save_to_duckdb(WRAPPER, node_id="w", session_id="alice-token")

        self.assertEqual(self.wraps(wrapper), [A, B])

    def test_anything_else_names_nothing(self):
        table = save_to_duckdb(pd.DataFrame({"n": [1]}), node_id="n")
        a_dict = save_to_duckdb({"dataType": "dict", "data": [A]}, node_id="n")
        a_list = save_to_duckdb([A], node_id="n")

        for art_id in (table, a_dict, a_list, "1700000000000_cccccccc"):
            with self.subTest(art_id=art_id):
                self.assertEqual(self.wraps(art_id), [])

    def test_with_no_row_the_saved_file_a_run_reads_in_its_place_is_read(self):
        gone = "1700000000000_dddddddd"

        self.assertEqual(self.wraps(gone, savedPath=self.saved_file(WRAPPER)), [A, B])
        self.assertEqual(self.wraps(gone, savedPath=self.saved_file({"dataType": "dict", "data": [A]})), [])

    def test_a_call_names_an_artifact(self):
        self.assertEqual(self.client.get("/artifacts/wraps").status_code, 400)

    def test_each_raster_a_wrapper_holds_is_told_by_its_output_and_its_part(self):
        """The part is the one in the output it was read from, not the
        raster's place in the wrapper. The outputs a run reads beside the
        wrapper are told as before."""
        wrapper = save_to_duckdb({"dataType": "outputs", "data": [
            {"dataType": "geodataframe", "data": {"type": "FeatureCollection", "features": []}, "layerName": "input_0"},
            raster(A, part=0, meta={"width": 4, "height": 3}),
            {"path": B, "dataType": "dataframe"},
            raster(A, part=3),
            raster(B),
        ]}, node_id="n")

        self.assertEqual(self.asked(wrapper), {"wraps": [B], "rasters": [[A, 0], [A, 3], [B, None]]})

    def test_one_raster_with_no_wrapper_around_it_is_told(self):
        """As an Autark node hands on one layer alone."""
        alone = save_to_duckdb(raster(A, part=2), node_id="n")

        self.assertEqual(self.asked(alone), {"wraps": [], "rasters": [[A, 2]]})
        self.assertEqual(
            self.asked("1700000000000_eeeeeeee", savedPath=self.saved_file(raster(B, part=1))),
            {"wraps": [], "rasters": [[B, 1]]},
        )

    def test_a_raster_that_holds_no_data_is_told_by_the_output_it_names(self):
        """As an Autark node hands on an output that is one raster, beside a
        layer of its own or alone."""
        whole = {"dataType": "raster", "artifact": A, "layerName": "input_1"}
        layer = {"dataType": "geodataframe", "data": {"type": "FeatureCollection", "features": []}, "layerName": "input_0"}

        for handed_on in ({"dataType": "outputs", "data": [layer, whole]}, whole):
            with self.subTest(handed_on=handed_on):
                stored = save_to_duckdb(handed_on, node_id="n")

                self.assertEqual(self.asked(stored), {"wraps": [], "rasters": [[A, None]]})

    def test_a_raster_that_is_not_an_element_itself_or_names_no_place_is_not_told(self):
        heatmap = {"type": "FeatureCollection", "features": []}
        for held in (
            {"dataType": "outputs", "data": [raster(A, part=0)]},
            {"dataType": "list", "data": [raster(A, part=0)]},
            {"rows": raster(A, part=0)},
            raster(),
            raster(""),
            raster(5, part=0),
            raster(A, part="0"),
            raster(A, part=True),
            raster(A, part=-1),
            raster(A, part=1.5),
            {**raster(A, part=0), "data": heatmap},
            {**raster(A, part=0), "data": None},
            {"dataType": "raster", "layerName": "input_1"},
            {"dataType": "raster", "artifact": A, "part": -1},
            {"dataType": "geodataframe", "data": heatmap, "artifact": A, "part": 0},
        ):
            with self.subTest(held=held):
                wrapper = save_to_duckdb({"dataType": "outputs", "data": [held]}, node_id="n")

                self.assertEqual(self.asked(wrapper), {"wraps": [], "rasters": []})

    def test_it_is_read_under_the_session_the_request_names(self):
        """The row of another session is not read: the saved output's own file
        is, in its place."""
        stored = save_to_duckdb(
            {"dataType": "outputs", "data": [raster(A, part=0), {"path": A}]}, node_id="n", session_id="alice-token",
        )
        saved = self.saved_file({"dataType": "outputs", "data": [raster(B, part=1), {"path": B}]})
        from_the_row = {"wraps": [A], "rasters": [[A, 0]]}

        self.assertEqual(self.asked(stored, savedPath=saved), from_the_row)
        self.assertEqual(self.asked(stored, "alice-token", savedPath=saved), from_the_row)
        self.assertEqual(self.asked(stored, "read-0a1b", savedPath=saved), {"wraps": [B], "rasters": [[B, 1]]})
        self.assertEqual(self.asked(stored, "read-0a1b"), {"wraps": [], "rasters": []})

    def test_a_wrapper_it_cannot_describe_names_neither(self):
        from utk_curio.sandbox.util import parsers, staging

        stored = save_to_duckdb({"dataType": "outputs", "data": [raster(A, part=0)]}, node_id="n")
        neither = {"wraps": None, "rasters": None}

        with unittest.mock.patch.object(parsers, "MAX_JSON_BYTES", 16):
            self.assertEqual(self.asked(stored), neither)

        # A wrapper of more than the server parses itself is told by a read,
        # whose answer is checked before it is one.
        told = {"refs": [], "rasters": True, "places": [[A, 0]]}
        with unittest.mock.patch.object(staging, "WRAPPER_PARSED_HERE", 16):
            self.assertEqual(self.asked(stored), {"wraps": [], "rasters": [[A, 0]]})
            for places in (None, A, [A], [[A]], [[A, 0, 0]], [["", 0]], [[5, 0]], [[A, "0"]], [[A, True]], [[A, -1]]):
                with self.subTest(places=places), unittest.mock.patch.object(
                    staging, "_wrapper_refs_read", lambda _held, _path, places=places: {**told, "places": places},
                ):
                    self.assertEqual(self.asked(stored), neither)


if __name__ == "__main__":
    unittest.main()
