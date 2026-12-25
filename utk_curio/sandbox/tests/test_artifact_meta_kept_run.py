"""``/artifact-meta`` says whether a kept run made an artifact, never its session.

The backend asks before it hands a dataflow's saved output name to a kept
session (``backend/app/execution/node_exec._kept_run``): the sandbox lets a
kept session read every kept run's artifacts in its store, so a name another
kept run made must not reach one. What a run of an account's dataflow made is
in that account's folder, and is told to the session that names it alone.
"""

import os
import unittest.mock
from pathlib import Path
from tempfile import TemporaryDirectory

import pandas as pd

from utk_curio.common.kept_sessions import SESSION_HEADER, new_session_id, results_folder
from utk_curio.sandbox.app import app
from utk_curio.sandbox.util.db import init_db, release_connection
from utk_curio.sandbox.util.parsers import save_to_duckdb


class ArtifactMetaKeptRunTestCase(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        env = unittest.mock.patch.dict(os.environ, {
            "CURIO_LAUNCH_CWD": self._tmp.name,
            "CURIO_SHARED_DATA": "./.curio/data/",
            "CURIO_STATE_DIR": str(Path(self._tmp.name) / ".curio"),
        })
        env.start()
        self.addCleanup(env.stop)
        (Path(self._tmp.name) / ".curio" / "data").mkdir(parents=True, exist_ok=True)
        release_connection()
        self.addCleanup(release_connection)
        init_db()

    def meta(self, art_id):
        response = self.client.get("/artifact-meta", query_string={"fileName": art_id})
        self.assertEqual(response.status_code, 200, response.data)
        return response.get_json()

    def test_a_kept_runs_artifact_says_so_and_no_other_does(self):
        session = new_session_id()
        kept = save_to_duckdb(pd.DataFrame({"n": [1]}), node_id="n", session_id=session)
        signed_in = save_to_duckdb(pd.DataFrame({"n": [1]}), node_id="n", session_id="alice-token")
        untagged = save_to_duckdb(pd.DataFrame({"n": [1]}), node_id="n")

        self.assertIs(self.meta(kept)["keptRun"], True)
        self.assertIs(self.meta(signed_in)["keptRun"], False)
        self.assertIs(self.meta(untagged)["keptRun"], False)
        self.assertNotIn(session, str(self.meta(kept)))
        self.assertNotIn("alice-token", str(self.meta(signed_in)))

    def test_an_accounts_result_is_told_to_the_session_that_names_it_alone(self):
        session = new_session_id("7")
        kept = save_to_duckdb(pd.DataFrame({"n": [1]}), node_id="n", session_id=session)

        def asked(headers):
            return self.client.get("/artifact-meta", query_string={"fileName": kept}, headers=headers)

        told = asked({SESSION_HEADER: session}).get_json()

        self.assertEqual((told["kind"], told["keptRun"]), ("dataframe", True))
        self.assertEqual(told["value_str"], str(results_folder(session) / f"{kept}.parquet"))
        self.assertTrue(Path(told["value_str"]).is_file())
        for headers in ({}, {SESSION_HEADER: "alice-token"}, {SESSION_HEADER: new_session_id("7")}):
            self.assertEqual(asked(headers).status_code, 404, headers)


if __name__ == "__main__":
    unittest.main()
