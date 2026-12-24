"""``/exec`` reads an upstream output the way ``/get`` does (#408, #407).

A saved dataflow restores each node's output by name, and the backend names,
for each input that is a saved output of the run's dataflow, the file its
owner's Data Catalog keeps (``backend/app/execution/node_exec.resolve_saved_inputs``,
handed over as ``saved_paths``). ``/get`` serves those files in place when the
session-tagged store cannot (``test_get_saved_output_in_place``). ``/exec`` once
did not: its input load asked the store only, so after a reopen under a new
sign-in, running a downstream node failed with "No artifact with id" for an
upstream output the canvas was showing as done. The only way through was to
re-run the whole chain, which is the memory pressure #408 describes.

These pin the same rule for the two execution paths: in-process (``/exec``)
and isolated (``staging.stage_input``, which stages inputs for a forked child).
Nothing reads a copy of a saved output in the shared data directory: the
backend no longer makes one.
"""

import os
import shutil
import textwrap
import unittest.mock
from pathlib import Path
from tempfile import TemporaryDirectory

import pandas as pd
import pytest

from utk_curio.sandbox.app import app
from utk_curio.sandbox.util import parsers, staging
from utk_curio.sandbox.util.db import init_db, release_connection


class ExecReadsSavedInputTestCase(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        env = unittest.mock.patch.dict(os.environ, {
            "CURIO_LAUNCH_CWD": self._tmp.name,
            "CURIO_SHARED_DATA": "./.curio/data/",
            "CURIO_ISOLATION": "off",
        })
        env.start()
        self.addCleanup(env.stop)
        self.data_dir = Path(self._tmp.name) / ".curio" / "data"
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.dataset = Path(self._tmp.name) / ".curio" / "users" / "1" / "datasets" / "computed.df.loader@1" / "data"
        self.dataset.mkdir(parents=True)
        release_connection()
        self.addCleanup(release_connection)
        init_db()
        self.frame = pd.DataFrame({"n": [1, 2, 3], "label": ["a", "b", "c"]})

    def exec_on(self, file_path, session_id, saved_paths=None):
        response = self.client.post("/exec", json={
            "code": textwrap.indent("return int(input_0['n'].sum())\n", "    "),
            "file_path": file_path,
            "nodeType": "PYTHON_COMPUTATION",
            "dataType": "dataframe",
            "session_id": session_id,
            "saved_paths": saved_paths or {},
        })
        self.assertEqual(response.status_code, 200, response.data)
        return response.get_json()

    def saved_file(self, name):
        """The table a save installed for *name*: the run's dataset parquet
        and its ``.decode.json``, moved into the node's computed dataset, as
        the Data Catalog keeps it. Returns what the backend hands over."""
        generated = parsers.save_dataset_parquet(self.frame, "dataframe")
        held = self.dataset / generated
        for made in self.data_dir.glob(generated + "*"):
            shutil.move(str(made), str(self.dataset / made.name))
        return {name: {"path": str(held), "dataType": "dataframe"}}

    def another_sessions_saved_output(self):
        """An output a previous sign-in produced and its dataflow saved."""
        art_id = parsers.save_to_duckdb(self.frame, node_id="loader", session_id="old-session")
        return art_id, self.saved_file(art_id)

    def test_a_saved_dataset_parquet_is_an_input(self):
        name = "1700000000000_deadbeef_output.parquet"
        saved = self.saved_file(name)

        body = self.exec_on(name, "next-session", saved)

        self.assertEqual(body["stderr"], "")
        self.assertTrue(body["output"]["path"])

    def test_another_sessions_output_is_read_from_its_saved_file(self):
        art_id, saved = self.another_sessions_saved_output()

        body = self.exec_on(art_id, "next-session", saved)

        self.assertEqual(body["stderr"], "")
        self.assertEqual(parsers.load_from_duckdb(body["output"]["path"]), 6)

    def test_a_copy_in_the_shared_data_directory_is_not_an_input(self):
        """What a project load once copied there, under the output's name."""
        art_id = parsers.save_to_duckdb(self.frame, node_id="loader", session_id="old-session")
        generated = parsers.save_dataset_parquet(self.frame, "dataframe")
        (self.data_dir / art_id).write_bytes((self.data_dir / generated).read_bytes())

        body = self.exec_on(art_id, "next-session")

        self.assertIn("No artifact with id", body["stderr"])
        self.assertFalse(body["output"]["path"])

    def test_the_owning_session_still_reads_the_store(self):
        art_id = parsers.save_to_duckdb(self.frame, node_id="loader", session_id="s1")

        body = self.exec_on(art_id, "s1")

        self.assertEqual(body["stderr"], "")
        self.assertEqual(parsers.load_from_duckdb(body["output"]["path"]), 6)

    def test_a_name_that_is_nowhere_is_still_an_error(self):
        body = self.exec_on("1700000000000_deadbeef", "next-session")

        self.assertIn("No artifact with id", body["stderr"])
        self.assertFalse(body["output"]["path"])

    def test_staging_for_an_isolated_child_uses_the_saved_file(self):
        art_id, saved = self.another_sessions_saved_output()
        scratch = Path(self._tmp.name) / "scratch"
        scratch.mkdir()

        spec = staging.stage_input(art_id, scratch, session_id="next-session", saved_paths=saved)

        self.assertEqual(spec["kind"], "dataframe")
        staged = pd.read_parquet(scratch / spec["file"])
        self.assertEqual(int(staged["n"].sum()), 6)


#: What a JavaScript node returns that is saved as a table, and what a Python
#: node reads that table as.
JAVASCRIPT_TABLES = {
    "rows": ("return [{n: 1}, {n: 2}];", "DataFrame"),
    "features": (
        "return {type: 'FeatureCollection', features: [1, 2].map((n) => ({type: 'Feature', properties: {n}, "
        "geometry: {type: 'Point', coordinates: [n, 0]}}))};",
        "GeoDataFrame",
    ),
}


def _output_of(route, code, session_id, **more):
    """The output of a node of *code*, run by *route* under *session_id*."""
    body = app.test_client().post(route, json={
        "code": code, "file_path": "", "nodeType": "node", "dataType": "", "session_id": session_id,
        "save_dataset": False, **more,
    }).get_json()
    assert body["output"]["path"], body["stderr"]
    return body["output"]


@pytest.mark.parametrize("returned", list(JAVASCRIPT_TABLES))
def test_a_javascript_nodes_saved_table_is_an_input_with_isolation_on_as_with_it_off(
    read_children, monkeypatch, returned,
):
    """What a JavaScript node returned is recorded as the list or dict it is,
    and the file saved of it holds its rows as a table. Under the next sign-in
    a Python node and a JavaScript node below it read that table, whether
    isolation is on or off."""
    from utk_curio.sandbox.app import api

    code, kind = JAVASCRIPT_TABLES[returned]
    made = _output_of("/execJs", code, "old-session", save_dataset=True)
    saved = read_children.folder / "saved.parquet"
    shutil.copy(read_children.folder / "data" / "artifacts" / f"{made['dataset']}.parquet", saved)
    its_input = {
        "file_path": made["dataset"], "dataType": made["dataType"], "input_slots": [0],
        "saved_paths": {made["dataset"]: {"path": str(saved), "dataType": made["dataType"]}},
    }

    def run_the_nodes_below():
        nodes = {
            "/exec": "    return [type(input_0).__name__, input_0['n'].tolist()]\n",
            "/execJs": "return input_0;",
        }
        return [_output_of(route, node, "next-session", **its_input)["path"] for route, node in nodes.items()]

    isolated = run_the_nodes_below()
    monkeypatch.setattr(api, "_isolation_state", False)
    monkeypatch.setenv("CURIO_ISOLATION", "off")
    in_process = run_the_nodes_below()

    # Read once isolation is off: with it on, this process parses no node's JSON.
    read_isolated, read_in_process = (
        [parsers.load_from_duckdb(path) for path in paths] for paths in (isolated, in_process)
    )
    assert read_isolated[0] == [kind, [1, 2]]
    assert read_isolated == read_in_process
