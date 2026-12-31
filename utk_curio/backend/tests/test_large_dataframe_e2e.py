"""End-to-end timeout-stress test: load a very large DataFrame, then fetch a preview.

This test spins up the **sandbox** subprocess on a free port and points the
in-process Flask backend at it via monkey-patching. It then exercises the
full bridge:

    POST /processPythonCode    (backend -> sandbox /exec)
    GET  /get-preview          (backend -> sandbox /get with maxRows)
    GET  /get                  (backend -> sandbox /get full payload)

The test is intentionally heavy so it stresses the new timeout knobs
(``SANDBOX_EXEC_TIMEOUT``, ``SANDBOX_GET_TIMEOUT``) and verifies that:

1. The DataFrame survives the parquet round-trip through DuckDB intact.
2. ``/get-preview`` returns exactly the documented 100 rows alongside the
   real ``totalRows`` count.
3. ``/get`` returns the full payload — this is the request that used to
   surface as ``NetworkError when attempting to fetch resource`` when the
   60s ``timeout`` in routes.py was hit.

Skipped automatically when the sandbox subprocess cannot be started in
the test environment (e.g. CI without geopandas / rasterio installed).
"""
from __future__ import annotations

import contextlib
import os
import shutil
import socket
import subprocess
import sys
import textwrap
import time
import unittest
from unittest.mock import MagicMock, patch

import requests
from flask import Flask

REPO_ROOT = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "..", "..")
)
SANDBOX_BOOT_TIMEOUT_S = 90  # importing geopandas / rasterio is slow on a cold cache

# Dedicated DuckDB store, so this test cannot collide with a running
# `curio start` writing to the same path. Relative because the sandbox
# subprocess resolves it against REPO_ROOT (its cwd).
SHARED_DATA_REL = ".curio/test-large-df-data/"
WATCHDOG_DATA_REL = ".curio/test-watchdog-data/"


def _remove_shared_data(rel_path: str) -> None:
    """Delete one of this module's dedicated DuckDB stores.

    Best-effort: a leaked handle from the sandbox subprocess must not fail an
    otherwise-passing test, and the next run recreates the directory anyway.
    """
    shutil.rmtree(os.path.join(REPO_ROOT, rel_path.rstrip("/")), ignore_errors=True)


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _wait_for_live(port: int, proc: subprocess.Popen, deadline: float) -> bool:
    """Poll the sandbox /live endpoint until it responds 200 or the deadline passes."""
    while time.time() < deadline:
        with contextlib.suppress(requests.RequestException):
            r = requests.get(f"http://127.0.0.1:{port}/live", timeout=2)
            if r.status_code == 200:
                return True
        if proc.poll() is not None:
            return False
        time.sleep(0.5)
    return False


def _process_has_exited(pid: int) -> bool:
    """Has the process at *pid* exited, counting an unreaped zombie as exited?

    ``psutil.pid_exists`` asks the wrong question on POSIX. A process that has
    exited but has not been waited on is a zombie, and it keeps a ``/proc``
    entry, so ``pid_exists`` still returns True. Inside the Docker image PID 1
    is ``exec python curio.py start``, which does not reap orphans, so a
    reloader worker that self-destructs exactly as intended lingers as a zombie
    indefinitely.

    What this test actually cares about is whether the worker released the
    DuckDB lock and its file descriptors, and a zombie has released both. On
    Windows there are no zombies, so this is equivalent to ``pid_exists``
    there.
    """
    try:
        import psutil  # type: ignore

        return psutil.Process(pid).status() == psutil.STATUS_ZOMBIE
    except ImportError:
        return True
    except Exception:
        # NoSuchProcess, or AccessDenied on a pid we no longer own.
        return True


def _describe_processes(pids) -> str:
    """pid -> status, for a failure message that says what was actually seen."""
    try:
        import psutil  # type: ignore
    except ImportError:
        return str(list(pids))
    described = []
    for pid in pids:
        try:
            described.append(f"{pid}={psutil.Process(pid).status()}")
        except Exception:
            described.append(f"{pid}=gone")
    return ", ".join(described) or "none"


def _shutdown_sandbox(proc: subprocess.Popen) -> None:
    """Cleanly shut down the sandbox subprocess.

    Just sends the platform-appropriate terminate signal. The sandbox itself
    is responsible for taking down any reloader-spawned worker (see
    ``_kill_descendants`` and ``_self_destruct_when_parent_dies`` in
    ``utk_curio/sandbox/server.py``). The leak guard in this helper is a
    safety net only — if it ever has to actually kill anything, the
    sandbox-side cleanup has regressed.
    """
    if proc is None or proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()


class TestLargeDataFrameE2E(unittest.TestCase):
    """Stress-test the full backend <-> sandbox bridge with a 50M-row DataFrame."""

    sandbox_proc: subprocess.Popen | None = None
    sandbox_port: int = 0

    @classmethod
    def setUpClass(cls):
        # Start a sandbox subprocess on a free port
        cls.sandbox_port = _free_port()
        env = os.environ.copy()
        env["FLASK_SANDBOX_HOST"] = "127.0.0.1"
        env["FLASK_SANDBOX_PORT"] = str(cls.sandbox_port)
        env["CURIO_LAUNCH_CWD"] = REPO_ROOT
        # Use a dedicated DuckDB store so the test cannot collide with a running
        # `curio start` instance writing to the same path.
        env["CURIO_SHARED_DATA"] = SHARED_DATA_REL
        env["PYTHONUNBUFFERED"] = "1"
        env["FLASK_USE_RELOADER"] = "0"

        try:
            cls.sandbox_proc = subprocess.Popen(
                [sys.executable, "-m", "utk_curio.sandbox.server"],
                env=env,
                cwd=REPO_ROOT,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
            )
        except OSError as e:
            raise unittest.SkipTest(f"Could not spawn sandbox: {e}")

        deadline = time.time() + SANDBOX_BOOT_TIMEOUT_S
        if not _wait_for_live(cls.sandbox_port, cls.sandbox_proc, deadline):
            # Capture a slice of stdout for diagnosis, then skip cleanly.
            try:
                stdout, _ = cls.sandbox_proc.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                stdout = b""
            _shutdown_sandbox(cls.sandbox_proc)
            tail = (stdout or b"").decode(errors="replace")[-2000:]
            raise unittest.SkipTest(
                f"Sandbox did not become ready within {SANDBOX_BOOT_TIMEOUT_S}s. "
                f"Sandbox log tail:\n{tail}"
            )

        # Build a Flask app with just the API blueprint and point it at the live sandbox.
        from utk_curio.backend.app.api.routes import bp
        from utk_curio.backend.app.execution import sandbox_client

        cls._original_api_port = sandbox_client.api_port
        sandbox_client.api_port = cls.sandbox_port

        cls.app = Flask(__name__)
        cls.app.register_blueprint(bp)
        cls.client = cls.app.test_client()
        cls._sandbox_client = sandbox_client

        # Stub auth — same pattern as TestSandboxTransportErrors.
        cls._user_patch = patch(
            "utk_curio.backend.app.users.dependencies.get_current_user",
            return_value=MagicMock(is_guest=False),
        )
        cls._user_patch.start()

    @classmethod
    def tearDownClass(cls):
        _shutdown_sandbox(cls.sandbox_proc)

        # Restore the sandbox client's port so subsequent tests in the same
        # process see the original value.
        if hasattr(cls, "_sandbox_client") and hasattr(cls, "_original_api_port"):
            cls._sandbox_client.api_port = cls._original_api_port

        if hasattr(cls, "_user_patch"):
            cls._user_patch.stop()

        # Drop the dedicated DuckDB store. Each run of this test spills a
        # 50M-row DataFrame to parquet (gigabytes per artifact); without this
        # the directory accumulates across runs until the disk fills, which
        # surfaces as unrelated IOExceptions all over the suite.
        _remove_shared_data(SHARED_DATA_REL)

    def _auth_headers(self):
        return {"Authorization": "Bearer test-token"}

    def _run_load(self, code: str, *, node_type: str = "DATA_LOADING"):
        """Indent the user code as a function body (mirrors PythonInterpreter.ts)
        and POST to /processPythonCode. Returns the parsed JSON response."""
        indented = textwrap.indent(textwrap.dedent(code).strip("\n"), "    ") + "\n"
        resp = self.client.post(
            "/processPythonCode",
            json={"code": indented, "nodeType": node_type, "input": {}},
            headers=self._auth_headers(),
        )
        return resp

    def test_one_million_row_load_and_preview(self):
        """The original NetworkError reproducer: 50M-row DataFrame load,
        then preview. Should complete well under the new 600s / 300s timeouts."""
        code = """\
            import pandas as pd
            import numpy as np
            rng = np.random.default_rng(42)
            n = 50_000_000
            df = pd.DataFrame({
                'id': np.arange(n, dtype=np.int64),
                'value': rng.standard_normal(n),
                'category': rng.choice(['A', 'B', 'C', 'D'], n),
                'lat': rng.uniform(41.6, 42.1, n),
                'lon': rng.uniform(-87.95, -87.5, n),
            })
            return df
        """

        # Step 1: load — exercises /processPythonCode + sandbox /exec + save_to_duckdb.
        t0 = time.perf_counter()
        load_resp = self._run_load(code)
        load_elapsed = time.perf_counter() - t0

        self.assertEqual(load_resp.status_code, 200, load_resp.data)
        load_body = load_resp.get_json()
        self.assertEqual(load_body["stderr"], "", load_body["stderr"])
        artifact_id = load_body["output"]["path"]
        self.assertTrue(artifact_id, "no artifact id returned")
        self.assertEqual(load_body["output"]["dataType"], "dataframe")
        # Generous upper bound: real measurements are ~30-120s for 50M rows.
        # The new SANDBOX_EXEC_TIMEOUT is 600s so anything under that is
        # acceptable; we cap the assert at 300s to catch a regression where
        # something becomes pathologically slow.
        self.assertLess(load_elapsed, 300, f"load took {load_elapsed:.1f}s")

        # Step 2: preview — exercises /get-preview + sandbox /get with maxRows.
        # This is the request a DATA_POOL display issues; before the fix it
        # could fail with a 60s timeout.
        t0 = time.perf_counter()
        preview_resp = self.client.get(
            f"/get-preview?fileName={artifact_id}",
            headers=self._auth_headers(),
        )
        preview_elapsed = time.perf_counter() - t0

        self.assertEqual(preview_resp.status_code, 200, preview_resp.data)
        preview_body = preview_resp.get_json()
        self.assertEqual(preview_body["dataType"], "dataframe")
        self.assertEqual(preview_body["totalRows"], 50_000_000)
        self.assertEqual(preview_body["previewRows"], 100)
        self.assertTrue(preview_body.get("preview"))
        # Confirm the preview really truncated by checking row count of a column.
        first_col_data = next(iter(preview_body["data"].values()))
        self.assertEqual(len(first_col_data), 100)
        self.assertLess(preview_elapsed, 60, f"preview took {preview_elapsed:.1f}s")

    def test_a_dict_of_tables_is_previewed_by_the_first_rows_of_each(self):
        """/get-preview of a dict of two long tables, one with shapes, and a
        list relays the first 100 rows of each table with how many it has, and
        the list whole, while /get answers every row and says nothing of a
        preview."""
        code = """\
            import geopandas as gpd
            import numpy as np
            import pandas as pd
            trip, place = np.arange(200_000), np.arange(20_000)
            return {
                'trips': pd.DataFrame({'trip': trip, 'fare': trip / 4}),
                'places': gpd.GeoDataFrame(
                    {'place': place}, geometry=gpd.points_from_xy(place % 360 - 180, place % 170 - 85), crs='EPSG:4326'),
                'names': [f'name {index}' for index in range(5000)],
            }
        """
        load_body = self._run_load(code).get_json()
        self.assertEqual(load_body["stderr"], "", load_body["stderr"])
        self.assertEqual(load_body["output"]["dataType"], "dict")
        artifact_id = load_body["output"]["path"]

        preview = self.client.get(f"/get-preview?fileName={artifact_id}", headers=self._auth_headers())
        whole = self.client.get(f"/get?fileName={artifact_id}", headers=self._auth_headers())

        self.assertEqual((preview.status_code, whole.status_code), (200, 200), preview.data[:500])
        self.assertLess(len(preview.data), 1_000_000)
        cut, full = preview.get_json()["data"], whole.get_json()["data"]
        self.assertEqual(
            {name: (part.get("preview"), part.get("previewRows"), part.get("totalRows")) for name, part in cut.items()},
            {"trips": (True, 100, 200_000), "places": (True, 100, 20_000), "names": (None, None, None)},
        )
        self.assertEqual(cut["trips"]["data"]["trip"], full["trips"]["data"]["trip"][:100])
        self.assertEqual(cut["places"]["data"]["features"], full["places"]["data"]["features"][:100])
        self.assertEqual(len(cut["names"]["data"]), 5000)
        self.assertEqual(cut["names"], full["names"])
        self.assertEqual(len(full["trips"]["data"]["trip"]), 200_000)
        self.assertEqual(len(full["places"]["data"]["features"]), 20_000)
        self.assertNotIn("totalRows", {key for part in full.values() for key in part})

    def test_worker_self_destructs_when_supervisor_killed(self):
        """Regression test for the parent-watchdog in sandbox/server.py.

        With ``use_reloader=True`` Werkzeug forks a supervisor + worker.
        Calling ``Popen.terminate()`` on the supervisor:

          - On POSIX, sends SIGTERM. The supervisor's signal handler runs
            and kills the worker on the way out.
          - On Windows, calls ``TerminateProcess`` directly. NO signal is
            delivered, so the supervisor's atexit/signal handlers never run.

        Without the parent-watchdog (``_self_destruct_when_parent_dies``),
        the Windows path leaves the worker alive holding the DuckDB lock.
        The next ``curio start`` then fails with "file in use".

        This test starts an *additional* sandbox subprocess (separate from
        the class-level one), snapshots its child PIDs, terminates it, and
        asserts every snapshotted PID is gone within a few seconds.
        """
        try:
            import psutil  # type: ignore
        except ImportError:
            self.skipTest("psutil not available")

        port = _free_port()
        env = os.environ.copy()
        env["FLASK_SANDBOX_HOST"] = "127.0.0.1"
        env["FLASK_SANDBOX_PORT"] = str(port)
        env["CURIO_LAUNCH_CWD"] = REPO_ROOT
        # Separate DuckDB store so a leak here is obvious and doesn't trash the
        # other tests' artifacts.
        env["CURIO_SHARED_DATA"] = WATCHDOG_DATA_REL
        env["PYTHONUNBUFFERED"] = "1"
        # The supervisor/worker pair IS the thing under test, so ask for the
        # reloader explicitly instead of inheriting whatever the environment
        # happens to say. Inside the Docker image os.environ carries
        # FLASK_USE_RELOADER=0 (docker-compose.yml disables it, because runtime
        # file writes trip the watcher and drop in-flight requests), which left
        # this test asserting that a reloader it had just disabled had spawned a
        # worker. It never surfaced because psutil was undeclared, so the skip
        # above fired in CI; declaring psutil made the test real.
        env["FLASK_USE_RELOADER"] = "1"

        proc = subprocess.Popen(
            [sys.executable, "-m", "utk_curio.sandbox.server"],
            env=env, cwd=REPO_ROOT,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        )
        try:
            deadline = time.time() + SANDBOX_BOOT_TIMEOUT_S
            self.assertTrue(
                _wait_for_live(port, proc, deadline),
                "second sandbox failed to come up",
            )

            # Snapshot the worker PID(s) BEFORE killing the supervisor —
            # once the supervisor is dead, its children records vanish.
            try:
                supervisor = psutil.Process(proc.pid)
                worker_pids = [c.pid for c in supervisor.children(recursive=True)]
            except psutil.NoSuchProcess:
                worker_pids = []
            self.assertGreaterEqual(
                len(worker_pids), 1,
                "expected the reloader to have spawned at least one worker",
            )

            # Hard-kill the supervisor specifically WITHOUT touching the worker —
            # this is the Windows TerminateProcess path that the watchdog
            # exists to handle.
            proc.kill()
            with contextlib.suppress(subprocess.TimeoutExpired):
                proc.wait(timeout=5)

            # Watchdog polls os.getppid() every 1s, so give it a generous
            # margin before declaring failure.
            deadline = time.time() + 10
            still_alive: list[int] = []
            while time.time() < deadline:
                still_alive = [pid for pid in worker_pids
                               if not _process_has_exited(pid)]
                if not still_alive:
                    break
                time.sleep(0.25)

            self.assertEqual(
                still_alive, [],
                f"sandbox worker(s) survived after the supervisor was killed, "
                f"so the parent-watchdog in sandbox/server.py "
                f"(_self_destruct_when_parent_dies) regressed. Observed: "
                f"{_describe_processes(worker_pids)}",
            )
        finally:
            _shutdown_sandbox(proc)
            _remove_shared_data(WATCHDOG_DATA_REL)
            # Best-effort cleanup of any survivor we still see (would only run
            # if the assertion above failed, in which case we don't want to
            # leak processes onto the host).
            for pid in worker_pids if 'worker_pids' in dir() else []:
                with contextlib.suppress(psutil.NoSuchProcess):
                    psutil.Process(pid).kill()

    def test_full_get_returns_complete_payload(self):
        """The /get path returns the *entire* DataFrame.

        Exercises the Arrow IPC content negotiation: client requests
        ``Accept: application/vnd.apache.arrow.stream`` and the sandbox reads
        the parquet artifact straight into a pyarrow.Table (no pandas
        materialization), then writes an IPC stream. This both validates the
        backend->sandbox timeout (regression of the old 60s NetworkError) and
        the parquet -> Arrow direct path."""
        import io
        import pyarrow.ipc as ipc

        code = """\
            import pandas as pd
            import numpy as np
            rng = np.random.default_rng(7)
            n = 10_000_000
            df = pd.DataFrame({
                'id': np.arange(n, dtype=np.int64),
                'value': rng.standard_normal(n),
            })
            return df
        """

        load_resp = self._run_load(code)
        self.assertEqual(load_resp.status_code, 200, load_resp.data)
        artifact_id = load_resp.get_json()["output"]["path"]

        t0 = time.perf_counter()
        get_resp = self.client.get(
            f"/get?fileName={artifact_id}",
            headers={
                **self._auth_headers(),
                "Accept": "application/vnd.apache.arrow.stream",
            },
        )
        get_elapsed = time.perf_counter() - t0

        self.assertEqual(get_resp.status_code, 200, get_resp.data[:500])
        self.assertEqual(get_resp.content_type, "application/vnd.apache.arrow.stream")
        self.assertEqual(get_resp.headers.get("X-Curio-Kind"), "dataframe")
        table = ipc.open_stream(io.BytesIO(get_resp.data)).read_all()
        self.assertEqual(table.num_rows, 10_000_000)
        self.assertEqual(set(table.column_names), {"id", "value"})
        # The new SANDBOX_GET_TIMEOUT is 300s; this should land well under
        # the OLD 60s limit too, but the test exists so a regression that
        # blows past 300s shows up clearly rather than as NetworkError.
        self.assertLess(get_elapsed, 300, f"/get took {get_elapsed:.1f}s")


if __name__ == "__main__":
    unittest.main()
