"""Isolation degrades on a developer laptop and fails closed in production.

**This suite must run on Windows, not be skipped there.** CI is Linux-only
(.github/workflows/docker-compose.yml runs on a self-hosted linux runner), so
nothing else in the project ever exercises the Windows fallback path. If these
were gated behind a POSIX skip, a change that broke `curio start` on Windows
would ship unnoticed.

``resolve_mode`` takes its capabilities as an argument precisely so the whole
decision table can be driven from any host.

At run time the rule holds too: a hosted instance whose isolated runner cannot
start refuses the run, and its next run tries the start again, while a local
launch still runs the node in process
(``TestAHostedInstanceRunsNodeCodeOnlyInItsIsolatedRunner``).
"""

import json
import sys
import textwrap
import threading
import time
import unittest.mock

import pytest

from utk_curio.sandbox.isolation import mode
from utk_curio.sandbox.isolation.mode import IsolationUnavailable


def caps(*, fork=True, rlimit=True, seccomp=True, linux=True, platform="linux"):
    return {
        "platform": platform,
        "fork": fork,
        "rlimit": rlimit,
        "seccomp": seccomp,
        "linux": linux,
    }


WINDOWS = caps(fork=False, rlimit=False, seccomp=False, linux=False, platform="win32")
MACOS = caps(fork=True, rlimit=True, seccomp=False, linux=False, platform="darwin")
LINUX_NO_SECCOMP = caps(seccomp=False)
LINUX_FULL = caps()


class TestLocalLaunchDegrades(unittest.TestCase):
    """A missing capability must never stop a developer working."""

    def test_windows_auto_is_off_and_silent(self):
        resolved, reason = mode.resolve_mode("auto", hosted=False, caps=WINDOWS)
        self.assertEqual(resolved, mode.OFF)
        self.assertIsNone(reason, "the default local path should not nag")

    def test_windows_explicit_fork_falls_back_with_a_reason(self):
        resolved, reason = mode.resolve_mode("fork", hosted=False, caps=WINDOWS)
        self.assertEqual(resolved, mode.OFF)
        self.assertIsNotNone(reason)
        self.assertIn("os.fork", reason)
        self.assertIn("in-process", reason)

    def test_macos_explicit_fork_falls_back_locally(self):
        """fork and rlimits exist, so this read as isolable for a long time.

        It is not. ``confine`` calls ``prctl(PR_SET_NO_NEW_PRIVS)`` through
        ``libc.so.6`` before it does anything else, so macOS resolved to FORK
        and then killed every node at confinement - the one outcome a local
        launch is supposed to be protected from. The name of this test was
        right; its assertion was not.
        """
        resolved, reason = mode.resolve_mode("fork", hosted=False, caps=MACOS)
        self.assertEqual(resolved, mode.OFF)
        self.assertIsNotNone(reason)
        self.assertIn("Linux", reason)
        self.assertIn("in-process", reason)

    def test_linux_local_auto_stays_off(self):
        """Local single-user work does not pay the isolation cost by default."""
        resolved, reason = mode.resolve_mode("auto", hosted=False, caps=LINUX_FULL)
        self.assertEqual(resolved, mode.OFF)
        self.assertIsNone(reason)

    def test_linux_local_explicit_fork_is_honoured(self):
        resolved, reason = mode.resolve_mode("fork", hosted=False, caps=LINUX_FULL)
        self.assertEqual(resolved, mode.FORK)
        self.assertIsNone(reason)


class TestAutoIsOptInOnly(unittest.TestCase):
    """`auto` resolves to OFF everywhere, on purpose.

    Isolation is opt-in. Making `auto` isolate would silently move every hosted
    Linux instance onto the fork path the moment this shipped, and CI (Linux,
    --deploy) would be the first to run it. When child.confine() has actually
    been exercised, these expectations change deliberately, together with the
    AUTO branch in mode.resolve_mode.
    """

    def test_hosted_auto_does_not_isolate_even_where_it_could(self):
        resolved, reason = mode.resolve_mode("auto", hosted=True, caps=LINUX_FULL)
        self.assertEqual(resolved, mode.OFF)
        self.assertIsNotNone(reason, "a hosted instance must be told it is exposed")
        self.assertIn("CURIO_ISOLATION=fork", reason)

    def test_hosted_auto_does_not_raise_where_it_could_not_isolate(self):
        """CI runs Linux with --deploy and no pyseccomp; it must still boot."""
        for capabilities in (WINDOWS, MACOS, LINUX_NO_SECCOMP):
            with self.subTest(platform=capabilities["platform"]):
                resolved, _reason = mode.resolve_mode(
                    "auto", hosted=True, caps=capabilities
                )
                self.assertEqual(resolved, mode.OFF)

    def test_the_hosted_warning_states_the_actual_risk(self):
        _resolved, reason = mode.resolve_mode("auto", hosted=True, caps=LINUX_FULL)
        self.assertIn("shell access", reason)


class TestExplicitForkFailsClosedWhenHosted(unittest.TestCase):
    """Asking for isolation and not getting it must not pass silently."""

    def test_windows_hosted_explicit_fork_refuses_to_start(self):
        with self.assertRaises(IsolationUnavailable) as caught:
            mode.resolve_mode("fork", hosted=True, caps=WINDOWS)
        self.assertIn("os.fork", str(caught.exception))

    def test_macos_hosted_refuses_because_it_is_not_linux(self):
        """POSIX is not enough: confinement needs prctl, and hosting needs a
        syscall filter on top of it. Neither exists here."""
        with self.assertRaises(IsolationUnavailable) as caught:
            mode.resolve_mode("fork", hosted=True, caps=MACOS)
        self.assertIn("Linux", str(caught.exception))

    def test_linux_hosted_without_pyseccomp_refuses(self):
        with self.assertRaises(IsolationUnavailable) as caught:
            mode.resolve_mode("fork", hosted=True, caps=LINUX_NO_SECCOMP)
        self.assertIn("pyseccomp", str(caught.exception))

    def test_linux_hosted_with_everything_isolates(self):
        resolved, reason = mode.resolve_mode("fork", hosted=True, caps=LINUX_FULL)
        self.assertEqual(resolved, mode.FORK)
        self.assertIsNone(reason)

    def test_the_refusal_names_a_way_out(self):
        """An operator hitting this at 3am needs the next step in the message."""
        with self.assertRaises(IsolationUnavailable) as caught:
            mode.resolve_mode("fork", hosted=True, caps=WINDOWS)
        message = str(caught.exception)
        self.assertIn("CURIO_ISOLATION=off", message)
        self.assertIn("Docker", message)


class TestExplicitOff(unittest.TestCase):

    def test_off_is_honoured_locally_and_silently(self):
        resolved, reason = mode.resolve_mode("off", hosted=False, caps=LINUX_FULL)
        self.assertEqual(resolved, mode.OFF)
        self.assertIsNone(reason)

    def test_off_on_a_hosted_instance_is_allowed_but_loud(self):
        """The operator asked for it; they should still see what they bought."""
        resolved, reason = mode.resolve_mode("off", hosted=True, caps=LINUX_FULL)
        self.assertEqual(resolved, mode.OFF)
        self.assertIsNotNone(reason)
        self.assertIn("shell access", reason)


class TestInvalidInput(unittest.TestCase):

    def test_an_unknown_mode_is_rejected(self):
        for requested in ("sandbox", "true", "1", "fork-please"):
            with self.subTest(requested=requested):
                with self.assertRaises(IsolationUnavailable):
                    mode.resolve_mode(requested, hosted=False, caps=LINUX_FULL)

    def test_mode_is_case_and_space_insensitive(self):
        resolved, _ = mode.resolve_mode("  FORK ", hosted=False, caps=LINUX_FULL)
        self.assertEqual(resolved, mode.FORK)

    def test_none_means_auto(self):
        resolved, _ = mode.resolve_mode(None, hosted=False, caps=LINUX_FULL)
        self.assertEqual(resolved, mode.OFF)


class TestEnvironmentReading(unittest.TestCase):

    def test_hosted_is_read_from_curio_no_auth(self):
        for value, expected in (("0", True), ("false", True), ("off", True),
                                ("1", False), ("true", False)):
            with self.subTest(value=value):
                _requested, hosted = mode.mode_from_environment(
                    {"CURIO_NO_AUTH": value}
                )
                self.assertEqual(hosted, expected)

    def test_mode_defaults_to_auto_when_unset(self):
        requested, hosted = mode.mode_from_environment({})
        self.assertEqual(requested, mode.AUTO)
        self.assertFalse(hosted)

    def test_resolve_from_environment_threads_both_values(self):
        with self.assertRaises(IsolationUnavailable):
            mode.resolve_from_environment(
                {"CURIO_ISOLATION": "fork", "CURIO_NO_AUTH": "0"}, caps=WINDOWS
            )


class TestWarnOnce(unittest.TestCase):

    def setUp(self):
        mode.reset_warning_state()

    def tearDown(self):
        mode.reset_warning_state()

    def test_the_reason_is_printed_once_across_many_executions(self):
        with unittest.mock.patch("builtins.print") as printed:
            for _ in range(5):
                mode.warn_once("falling back")
        self.assertEqual(printed.call_count, 1)

    def test_an_empty_reason_prints_nothing(self):
        with unittest.mock.patch("builtins.print") as printed:
            mode.warn_once(None)
            mode.warn_once("")
        self.assertEqual(printed.call_count, 0)


class TestExecStillWorksWhenIsolationIsUnavailable(unittest.TestCase):
    """The end-to-end shape of the fallback, through the real /exec route.

    This is the test that would have caught a broken Windows launch. Asking for
    isolation on a platform that cannot provide it must still execute the node,
    via the in-process path, and return the normal response.
    """

    @classmethod
    def setUpClass(cls):
        from utk_curio.sandbox.app import app

        cls.client = app.test_client()

    def setUp(self):
        from utk_curio.sandbox.app import api

        self._api = api
        self._previous = api._isolation_state
        api._isolation_state = None
        mode.reset_warning_state()

    def tearDown(self):
        self._api._isolation_state = self._previous
        mode.reset_warning_state()

    def _post(self):
        response = self.client.post(
            "/exec",
            json={
                "code": "    return 6 * 7\n",
                "file_path": "",
                "nodeType": "curio.builtin/python-computation",
                "dataType": "",
                "save_dataset": False,
            },
        )
        # The reply streams while the run runs (#889): read it while the
        # caller's environment still holds.
        response.get_data()
        return response

    def test_requesting_fork_on_an_unsupported_platform_still_runs_the_node(self):
        """On Windows and on macOS, as their capabilities read: the host stands
        in for each through the capabilities ``resolve_mode`` reads, so CI's
        Linux runs the fallback too."""
        for capabilities in (WINDOWS, MACOS):
            with self.subTest(platform=capabilities["platform"]):
                self._api._isolation_state = None
                mode.reset_warning_state()
                with unittest.mock.patch.object(mode, "capabilities", return_value=capabilities), \
                        unittest.mock.patch.dict("os.environ", {"CURIO_ISOLATION": "fork",
                                                                "CURIO_NO_AUTH": "1"}):
                    response = self._post()
                self.assertEqual(response.status_code, 200, response.data)
                body = response.get_json()
                self.assertEqual(body["stderr"], "")
                self.assertEqual(body["output"]["dataType"], "int")
                # It resolved off, so the node ran in process.
                self.assertIs(self._api._isolation_state, False)

    def test_the_default_path_is_unaffected(self):
        with unittest.mock.patch.dict("os.environ", {}, clear=False):
            import os as _os

            _os.environ.pop("CURIO_ISOLATION", None)
            response = self._post()
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.get_json()["stderr"], "")

    def test_an_invalid_mode_does_not_break_execution(self):
        """A typo in the flag must not take the sandbox down."""
        with unittest.mock.patch.dict("os.environ", {"CURIO_ISOLATION": "nonsense"}):
            response = self._post()
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.get_json()["output"]["dataType"], "int")


class TestRealCapabilitiesOnThisHost(unittest.TestCase):
    """Sanity-check the probe against the platform actually running the suite."""

    def test_capabilities_match_the_platform(self):
        caps_here = mode.capabilities()
        self.assertEqual(caps_here["fork"], hasattr(sys.modules["os"], "fork"))
        self.assertEqual(caps_here["linux"], sys.platform.startswith("linux"))
        if sys.platform == "win32":
            self.assertFalse(caps_here["fork"], "Windows has no os.fork")
            self.assertFalse(caps_here["seccomp"])

    def test_this_host_resolves_without_raising_for_a_local_launch(self):
        """Whatever machine this runs on, a local launch must always work."""
        resolved, _reason = mode.resolve_mode("auto", hosted=False)
        self.assertIn(resolved, (mode.OFF, mode.FORK))


# ---------------------------------------------------------------------------
# A run whose isolated runner cannot start, through the real /exec route.
# ---------------------------------------------------------------------------

#: What the backend's requests carry in these tests, as on a hosted instance.
TOKEN = "hosted-runner-token"

#: The session a JavaScript node's inputs are stored and read under.
SESSION = "hosted-runner"

#: The longest one request or one wait may take before its test fails, rather
#: than hangs.
WAIT = 60

#: What the refusal a run gets says, in part.
REFUSED = "could not start its isolated runner"

#: What the refusal says, in part, on a platform that cannot isolate.
CANNOT_ISOLATE = "cannot isolate node code on its platform"

#: What the monitor names a failed start of the zygote.
FAILED_START = "Could not start the execution zygote"

#: What it names a failed start of the zygote after it exited.
FAILED_RESTART = "Could not restart the execution zygote"


def _marking(mark):
    """A node's code that leaves the file *mark* behind if it runs, and
    returns 1."""
    return f"with open({str(mark)!r}, 'w') as mark:\n    mark.write('ran')\nreturn 1\n"


class _Post:
    """One POST of a node's *code* to ``/exec``, as a hosted instance's
    backend sends it, on a thread of its own."""

    def __init__(self, code):
        self._answer = {}
        self._thread = threading.Thread(target=self._send, args=(code,), daemon=True)
        self._thread.start()

    def _send(self, code):
        from utk_curio.sandbox.app import app
        from utk_curio.sandbox.app.auth import TOKEN_HEADER

        response = app.test_client().post(
            "/exec",
            headers={TOKEN_HEADER: TOKEN},
            json={
                "code": textwrap.indent(code, "    "),
                "file_path": "",
                "nodeType": "curio.builtin/python-computation",
                "dataType": "",
                "session_id": "hosted-runner",
                "save_dataset": False,
            },
        )
        # The reply streams while the run runs (#889): read to its end here.
        self._answer["reply"] = (response.status_code, response.get_data(as_text=True))

    def join(self, timeout=WAIT):
        self._thread.join(timeout)

    def answered(self):
        """Whether ``/exec`` has answered, to its reply's end."""
        return "reply" in self._answer

    def answer(self):
        """``(status, reply)``, or a failure when no answer came within WAIT
        seconds."""
        self.join()
        assert not self._thread.is_alive(), f"/exec did not answer within {WAIT} s"
        assert "reply" in self._answer, "/exec raised instead of answering"
        status, body = self._answer["reply"]
        return status, json.loads(body)


def _exec(code):
    return _Post(code).answer()


class _Starts:
    """``lifecycle.ensure_running``'s stand-in, which counts the starts: the
    k-th start fails when the k-th of *fails* is true, and starts after the
    last of them succeed."""

    def __init__(self, *fails):
        self.fails = list(fails)
        self.count = 0

    def __call__(self, config, **_kwargs):
        from utk_curio.sandbox.isolation import lifecycle

        self.count += 1
        if self.fails and self.fails.pop(0):
            raise lifecycle.ZygoteStartupError(
                "the execution zygote exited with 1 before becoming ready"
            )
        return config.socket_path


class _CountedLock:
    """A lock that says how many threads wait for it: a thread counts while
    an acquire blocks it."""

    def __init__(self):
        self._lock = threading.Lock()
        self._count = threading.Lock()
        self.waiting = 0

    def acquire(self, blocking=True, timeout=-1):
        if self._lock.acquire(False):
            return True
        if not blocking:
            return False
        with self._count:
            self.waiting += 1
        try:
            return self._lock.acquire(True, timeout)
        finally:
            with self._count:
                self.waiting -= 1

    def release(self):
        self._lock.release()

    def __enter__(self):
        self.acquire()
        return self

    def __exit__(self, *_exc):
        self.release()
        return False


def _assert_refused(status, reply, said=REFUSED):
    """*reply* is a refused run's: the run's own answer, at 200, with *said*
    on its stderr, marked as refused, and no output."""
    assert status == 200, reply
    assert "error" not in reply, f"the refusal is not the run's own answer: {reply}"
    assert said in reply["stderr"], reply
    assert reply.get("refused") == "runner-unavailable", f"the reply does not say the run was refused: {reply}"
    assert reply["stdout"] == [] and reply["output"] == {"path": "", "dataType": "str"}, reply


def _raster_read(route, folder, monkeypatch):
    """The keywords of *route*'s request to read a raster: ``/get``,
    ``/raster`` and ``/raster-picture`` of one stored as a Python node's
    output, ``/read`` of a dataset's extent from a GeoTIFF in the Data
    Catalog's folder."""
    from .conftest import _raster, _stored_with_rasters

    if route == "/read":
        # Only the launch folder's catalog is among the folders reads come from.
        for name in ("CURIO_STATE_DIR", "CURIO_CATALOG_ROOT", "CURIO_TESTING"):
            monkeypatch.delenv(name, raising=False)
        catalog = folder / "datasets"
        catalog.mkdir(exist_ok=True)
        _raster(catalog, "cells.tif", 4).close()
        return {"json": {
            "kind": "dataset.extent", "files": [{"path": str(catalog / "cells.tif")}],
            "options": {"format": "geotiff"},
        }}
    dem = _raster(folder, "dem.tif", 4)
    # A raster's picture names the most cells and the longest side it draws.
    bounds = {"maxCells": 100_000, "maxSide": 4096} if route == "/raster-picture" else {}
    return {"query_string": {"fileName": _stored_with_rasters(dem, None, dem), **bounds}}


def _within_wait(ask):
    """What *ask* returns, asked on a thread of its own, as :class:`_Post`
    sends a run: a failure, rather than a hang, when it does not answer
    within WAIT seconds."""
    answer = {}

    def asking():
        answer["value"] = ask()

    thread = threading.Thread(target=asking, daemon=True)
    thread.start()
    thread.join(WAIT)
    assert not thread.is_alive(), f"the sandbox did not answer within {WAIT} s"
    assert "value" in answer, "the request raised instead of answering"
    return answer["value"]


def _read_route(route, **asked):
    """``(status, body)`` of *route*'s answer, as a hosted instance's backend
    asks it: *body* as bytes. Asked on a thread of its own, within WAIT
    seconds."""
    from utk_curio.sandbox.app import app
    from utk_curio.sandbox.app.auth import TOKEN_HEADER

    def ask():
        method = "POST" if route == "/read" else "GET"
        response = app.test_client().open(route, method=method, headers={TOKEN_HEADER: TOKEN}, **asked)
        try:
            return response.status_code, response.get_data()
        finally:
            response.close()

    return _within_wait(ask)


def _reads_made_here(monkeypatch):
    """The reads this process makes itself from now on, in order: each kind
    of read it runs (``reads/kinds.py``), and each raster it opens with
    rasterio."""
    import rasterio

    from utk_curio.sandbox.reads import kinds

    made = []

    def recording(name, read):
        def recorded(*args, **kwargs):
            made.append(name)
            return read(*args, **kwargs)
        return recorded

    for name, read in list(kinds.KINDS.items()):
        monkeypatch.setitem(kinds.KINDS, name, recording(name, read))
    monkeypatch.setattr(rasterio, "open", recording("rasterio.open", rasterio.open))
    return made


def _javascript_runs(monkeypatch):
    """The inputs each JavaScript run is handed, its Node stood in: each run
    returns 1."""
    from utk_curio.sandbox.app import worker

    ran = []

    def run_js_script(code, inputs, **_kwargs):
        ran.append(inputs)
        return json.dumps({"success": True, "value": 1, "logs": []}), [], []

    monkeypatch.setattr(worker, "run_js_script", run_js_script)
    return ran


def _exec_js(file_path):
    """``(status, reply)`` of ``/execJs`` for a JavaScript node whose one
    circle gets the outputs *file_path* lists, as a hosted instance's backend
    sends it. Sent on a thread of its own, answered within WAIT seconds."""
    from utk_curio.sandbox.app import app
    from utk_curio.sandbox.app.auth import TOKEN_HEADER

    def send():
        response = app.test_client().post("/execJs", headers={TOKEN_HEADER: TOKEN}, json={
            "code": "return 1;", "file_path": file_path, "nodeType": "curio.builtin/js-computation",
            "dataType": "outputs", "session_id": SESSION, "save_dataset": False, "input_slots": [0],
            "saved_paths": {},
        })
        try:
            # The reply streams while the run runs (#889): read to its end here.
            return response.status_code, json.loads(response.get_data(as_text=True))
        finally:
            response.close()

    return _within_wait(send)


class TestAHostedInstanceRunsNodeCodeOnlyInItsIsolatedRunner:
    """A hosted instance asks for fork isolation, and the zygote first starts
    on its first run, after the boot. When the runner cannot start, the run is
    refused, as ``/exec`` answers every failure: at 200, with why on its
    stderr. Its code does not run, and the monitor records why. The next run
    tries the start again. A local launch still runs the node in process."""

    @pytest.fixture(autouse=True)
    def hosted(self, workspace, monkeypatch):
        """A hosted instance asking for fork isolation on a platform that has
        it, nothing resolved yet. Each test says how the zygote's start goes.
        Yields the test's folder."""
        from utk_curio.sandbox import metrics
        from utk_curio.sandbox.app import api
        from utk_curio.sandbox.app.auth import TOKEN_ENV
        from utk_curio.sandbox.isolation import lifecycle

        monkeypatch.setenv(TOKEN_ENV, TOKEN)
        monkeypatch.setenv("CURIO_NO_AUTH", "0")
        monkeypatch.setenv("CURIO_ISOLATION", "fork")
        monkeypatch.setattr(mode, "capabilities", lambda *_args, **_kwargs: LINUX_FULL)
        monkeypatch.setattr(api, "_isolation_state", None)
        # No zygote of these tests is ever up, so none is started again.
        monkeypatch.setattr(lifecycle, "restart_if_exited", lambda: None)
        mode.reset_warning_state()
        metrics.reset()
        yield workspace
        metrics.reset()
        mode.reset_warning_state()

    def test_a_run_whose_isolated_runner_cannot_start_is_refused(self, hosted, monkeypatch):
        from utk_curio.sandbox import metrics
        from utk_curio.sandbox.app import api
        from utk_curio.sandbox.isolation import lifecycle

        monkeypatch.setattr(lifecycle, "ensure_running", _Starts(True))
        mark = hosted / "ran"

        status, reply = _exec(_marking(mark))

        assert not mark.exists(), "the node ran in the sandbox's own process"
        assert metrics.snapshot()["inProcess"] == 0, metrics.snapshot()
        _assert_refused(status, reply)
        assert any(entry["summary"] == FAILED_START for entry in metrics.errors()), metrics.errors()
        assert api._isolation_active_label() == "pending", "a refused run reads as one run in process"

    def test_the_run_after_a_refused_one_tries_the_start_again(self, hosted, monkeypatch):
        from utk_curio.sandbox.isolation import lifecycle, runner

        starts = _Starts(True, False)
        monkeypatch.setattr(lifecycle, "ensure_running", starts)
        isolated = []

        def run_isolated(code, *_args, **_kwargs):
            isolated.append(code)
            return {"stdout": ["ran in the isolated runner"], "stderr": "", "output": {"path": "", "dataType": "str"}}

        monkeypatch.setattr(runner, "execute_isolated", run_isolated)

        _exec("return 1\n")
        status, reply = _exec("return 2\n")

        assert starts.count == 2, "the run after a refused one did not try the zygote's start again"
        assert isolated == [textwrap.indent("return 2\n", "    ")], (
            f"the run after the start did not go to the isolated runner: {isolated}"
        )
        assert status == 200 and reply["stdout"] == ["ran in the isolated runner"], reply

    def test_a_run_on_a_platform_that_cannot_isolate_is_refused(self, hosted, monkeypatch):
        from utk_curio.sandbox import metrics
        from utk_curio.sandbox.isolation import lifecycle

        monkeypatch.setattr(mode, "capabilities", lambda *_args, **_kwargs: LINUX_NO_SECCOMP)
        starts = _Starts()
        monkeypatch.setattr(lifecycle, "ensure_running", starts)
        mark = hosted / "ran"

        status, reply = _exec(_marking(mark))

        assert not mark.exists(), "the node ran in the sandbox's own process"
        assert metrics.snapshot()["inProcess"] == 0, metrics.snapshot()
        assert starts.count == 0, "a platform that cannot isolate started the zygote"
        _assert_refused(status, reply, said=CANNOT_ISOLATE)
        assert any("pyseccomp" in entry["detail"] for entry in metrics.errors()), metrics.errors()

    def test_a_local_launch_whose_isolated_runner_cannot_start_runs_the_node_in_process(self, hosted, monkeypatch):
        from utk_curio.sandbox import metrics
        from utk_curio.sandbox.isolation import lifecycle

        monkeypatch.setenv("CURIO_NO_AUTH", "1")
        monkeypatch.setattr(lifecycle, "ensure_running", _Starts(True))
        mark = hosted / "ran"

        status, reply = _exec(_marking(mark))

        assert status == 200 and reply["stderr"] == "", reply
        assert reply["output"]["dataType"] == "int", reply
        assert mark.exists(), "a local launch did not run the node in process"
        assert any(
            entry["summary"] == FAILED_START and "fell back" in entry["detail"] for entry in metrics.errors()
        ), metrics.errors()

    def test_runs_that_wait_while_the_start_fails_are_refused_with_it(self, hosted, monkeypatch):
        """Two runs arrive while one start of the zygote runs, and it fails:
        both are refused, and the second does not start the zygote again."""
        from utk_curio.sandbox.app import api
        from utk_curio.sandbox.isolation import lifecycle

        starting, failing = threading.Event(), threading.Event()
        starts = []

        def held_start(config, **_kwargs):
            starts.append(config)
            starting.set()
            failing.wait(WAIT)
            raise lifecycle.ZygoteStartupError("the execution zygote did not become ready")

        lock = _CountedLock()
        monkeypatch.setattr(api, "_isolation_lock", lock)
        monkeypatch.setattr(lifecycle, "ensure_running", held_start)

        posts = [_Post(_marking(hosted / "first"))]
        try:
            assert starting.wait(WAIT), "the first run never tried the zygote's start"
            posts.append(_Post(_marking(hosted / "second")))
            deadline = time.monotonic() + WAIT
            while lock.waiting < 1:
                assert time.monotonic() < deadline, "the second run never waited for the start"
                time.sleep(0.01)
        finally:
            # Both runs end before the test does, whatever it found.
            failing.set()
            for post in posts:
                post.join()
        answers = [post.answer() for post in posts]

        assert not (hosted / "second").exists(), "a run that waited for the start ran in the sandbox's own process"
        assert not (hosted / "first").exists(), "the node ran in the sandbox's own process"
        assert len(starts) == 1, "a run that waited while the start failed started the zygote again"
        for status, reply in answers:
            _assert_refused(status, reply)

    def test_a_run_waiting_for_the_start_is_refused_as_soon_as_a_start_fails(self, hosted, monkeypatch):
        """A run waits while the start is held. A start fails meanwhile: the
        run is refused within seconds, while the start is still held, rather
        than once it is let go."""
        from utk_curio.sandbox.app import api
        from utk_curio.sandbox.isolation import lifecycle

        starts = _Starts()
        monkeypatch.setattr(lifecycle, "ensure_running", starts)
        lock = _CountedLock()
        monkeypatch.setattr(api, "_isolation_lock", lock)
        mark = hosted / "ran"

        # The test holds the start, as a run starting the zygote does.
        lock.acquire()
        post = _Post(_marking(mark))
        try:
            deadline = time.monotonic() + WAIT
            while lock.waiting < 1:
                assert time.monotonic() < deadline, "the run never waited for the start"
                time.sleep(0.01)
            # A start fails while the run waits.
            monkeypatch.setattr(api._failed_starts, "count", api._failed_starts.count + 1)
            post.join(5)
            refused_in_time = post.answered()
        finally:
            # The run ends before the test does, whatever it found.
            lock.release()
            post.join()

        assert refused_in_time, "a run that waited while a start failed was not refused within 5 s"
        status, reply = post.answer()
        _assert_refused(status, reply)
        assert not mark.exists(), "the node ran in the sandbox's own process"
        assert starts.count == 0, "a run that waited while a start failed started the zygote"

    @pytest.mark.parametrize("route", ["/get", "/raster", "/raster-picture", "/read"])
    def test_a_read_of_a_raster_is_refused_when_the_runner_cannot_start(self, hosted, monkeypatch, route):
        """``/get``, ``/raster`` and ``/raster-picture`` of a stored raster,
        and ``/read`` of a dataset's extent, read it in a process of their
        own. When the isolated runner cannot start, the read is refused: 503
        ``runner-unavailable``, saying why, with no traceback, and nothing is
        read in the sandbox's own process."""
        from utk_curio.sandbox.isolation import lifecycle

        starts = _Starts(True)
        monkeypatch.setattr(lifecycle, "ensure_running", starts)
        asked = _raster_read(route, hosted, monkeypatch)
        made = _reads_made_here(monkeypatch)

        status, body = _read_route(route, **asked)

        assert status == 503, body[:2000]
        answer = json.loads(body)
        assert answer["error"] == "runner-unavailable", answer
        assert REFUSED in answer["message"], answer
        assert "traceback" not in answer, answer
        assert made == [], f"read in the sandbox's own process: {made}"
        assert starts.count == 1, "the read did not try the start"

    def test_the_read_after_a_refused_one_tries_the_start_again(self, hosted, monkeypatch):
        """A read refused because the isolated runner could not start keeps
        nothing: the next read tries the start again, and once the runner
        starts, the read goes to a process of its own."""
        from utk_curio.sandbox import reads
        from utk_curio.sandbox.app import api
        from utk_curio.sandbox.isolation import lifecycle

        starts = _Starts(True, False)
        monkeypatch.setattr(lifecycle, "ensure_running", starts)
        asked = _raster_read("/raster", hosted, monkeypatch)
        read_with = []

        def read(kind, inputs, options, isolation):
            # No zygote of these tests is up to read in: the read stands in.
            read_with.append(isolation)
            raise reads.ReadRefused(422, "unreadable", f"the read of a {kind} stood in")

        monkeypatch.setattr(api, "_read", read)

        first, first_body = _read_route("/raster", **asked)
        second, second_body = _read_route("/raster", **asked)

        assert first == 503, first_body[:2000]
        assert starts.count == 2, "the read after a refused one did not try the start again"
        assert second == 422, second_body[:2000]
        assert len(read_with) == 1 and read_with[0] is not None, f"the read did not go to a process of its own: {read_with}"

    def test_a_javascript_node_whose_input_holds_no_raster_runs_and_starts_nothing(self, hosted, monkeypatch):
        """A JavaScript node's input that holds no raster is read in the
        sandbox's own process, as with isolation off: the node runs on a
        hosted instance whose isolated runner cannot start, and no start is
        tried for it."""
        import pandas as pd

        from utk_curio.sandbox.app import worker
        from utk_curio.sandbox.isolation import lifecycle
        from utk_curio.sandbox.util.parsers import save_to_duckdb

        starts = _Starts(True)
        monkeypatch.setattr(lifecycle, "ensure_running", starts)
        ran = _javascript_runs(monkeypatch)
        worker._worker_init()
        table_id = save_to_duckdb(pd.DataFrame({"a": [1, 2]}), session_id=SESSION)

        status, reply = _exec_js([{"path": table_id}])

        assert starts.count == 0, "a JavaScript node whose input holds no raster started the isolated runner"
        assert status == 200 and reply["stderr"] == "", reply
        assert len(ran) == 1, "the node did not run"

    def test_a_javascript_node_whose_input_holds_a_raster_is_refused_when_the_runner_cannot_start(
        self, hosted, monkeypatch,
    ):
        """A JavaScript node's input that holds a raster is read in a process
        of its own. When the isolated runner cannot start, the run is refused
        as a Python node's is: at 200, saying why on its stderr, with no
        traceback, marked as refused, and Node does not start."""
        from utk_curio.sandbox.app import worker
        from utk_curio.sandbox.isolation import lifecycle

        from .conftest import _raster, _stored_with_rasters

        starts = _Starts(True)
        monkeypatch.setattr(lifecycle, "ensure_running", starts)
        ran = _javascript_runs(monkeypatch)
        worker._worker_init()
        dem = _raster(hosted, "dem.tif", 4)
        raster_id = _stored_with_rasters(dem, SESSION, dem)

        status, reply = _exec_js([{"path": raster_id}])

        assert "Traceback" not in reply["stderr"], reply
        _assert_refused(status, reply)
        assert ran == [], "Node started"
        assert starts.count == 1, "the run did not try the start"

    def test_a_local_launch_whose_runner_cannot_start_reads_a_raster_in_process(self, hosted, monkeypatch):
        """The control: a local launch whose isolated runner cannot start
        reads a stored raster in its own process, as it runs nodes there."""
        from utk_curio.sandbox.app import api
        from utk_curio.sandbox.isolation import lifecycle
        from utk_curio.sandbox.reads import geo_open

        monkeypatch.setenv("CURIO_NO_AUTH", "1")
        monkeypatch.setattr(lifecycle, "ensure_running", _Starts(True))
        # Only this sandbox's isolation says where it reads.
        monkeypatch.setattr(geo_open, "_servers", {"sandbox": api._reads_go_to_children})
        asked = _raster_read("/raster", hosted, monkeypatch)
        made = _reads_made_here(monkeypatch)

        status, body = _read_route("/raster", **asked)

        assert status == 200, body[:2000]
        assert "artifact.raster" in made, f"the raster was not read in the sandbox's own process: {made}"

    def test_a_run_whose_runner_exited_and_cannot_start_again_is_refused(self, hosted, monkeypatch):
        """The isolated runner started, then exited, and starting it again
        fails: the run is refused as one whose runner could not start, at
        200 with no output and marked as refused. Its code runs nowhere, the
        run is not counted, and the monitor records why."""
        from utk_curio.sandbox import metrics
        from utk_curio.sandbox.app import api
        from utk_curio.sandbox.isolation import lifecycle

        isolated = []

        def run_isolated(code, *_args, **_kwargs):
            isolated.append(code)
            return {"stdout": ["ran in the isolated runner"], "stderr": "", "output": {"path": "", "dataType": "str"}}

        def restart():
            raise lifecycle.ZygoteStartupError("the execution zygote exited with 1 before becoming ready")

        monkeypatch.setattr(api, "_isolation_state", (run_isolated, object()))
        monkeypatch.setattr(lifecycle, "restart_if_exited", restart)
        mark = hosted / "ran"

        status, reply = _exec(_marking(mark))

        _assert_refused(status, reply)
        assert isolated == [], "a run whose runner could not start again went to the runner"
        assert not mark.exists(), "the node ran in the sandbox's own process"
        counted = metrics.snapshot()
        assert (counted["isolated"], counted["inProcess"]) == (0, 0), f"a refused run was counted: {counted}"
        assert any(entry["summary"] == FAILED_RESTART for entry in metrics.errors()), metrics.errors()

    def test_a_read_whose_runner_exited_and_cannot_start_again_is_refused(self, hosted, monkeypatch):
        """A read of a raster, when the isolated runner exited and starting
        it again fails, is refused as one whose runner could not start: 503
        ``runner-unavailable``, saying why, and nothing is read."""
        from utk_curio.sandbox import reads
        from utk_curio.sandbox.app import api
        from utk_curio.sandbox.isolation import lifecycle

        def restart():
            raise lifecycle.ZygoteStartupError("the execution zygote exited with 1 before becoming ready")

        read_with = []

        def read(kind, inputs, options, isolation):
            # No zygote of these tests is up to read in: the read stands in.
            read_with.append(isolation)
            raise reads.ReadRefused(422, "unreadable", f"the read of a {kind} stood in")

        monkeypatch.setattr(api, "_isolation_state", (lambda *_args, **_kwargs: None, object()))
        monkeypatch.setattr(lifecycle, "restart_if_exited", restart)
        monkeypatch.setattr(api, "_read", read)
        asked = _raster_read("/raster", hosted, monkeypatch)
        made = _reads_made_here(monkeypatch)

        status, body = _read_route("/raster", **asked)

        assert status == 503, body[:2000]
        answer = json.loads(body)
        assert answer["error"] == "runner-unavailable", answer
        assert REFUSED in answer["message"], answer
        assert read_with == [] and made == [], f"read after all: {read_with} {made}"

    def test_a_javascript_node_whose_input_read_fails_for_its_own_reason_fails_as_the_nodes_own(
        self, hosted, monkeypatch,
    ):
        """The control: a JavaScript node's input that holds a raster is read
        in a process of its own, and that read fails for a reason of its
        own, a raster that cannot be read. The run fails as the node's own:
        why is on its stderr, with no mark, so the backend keeps it in the
        node's journal as for any failed run. Node does not start."""
        from utk_curio.sandbox import reads
        from utk_curio.sandbox.app import worker
        from utk_curio.sandbox.isolation import lifecycle

        from .conftest import _raster, _stored_with_rasters

        monkeypatch.setattr(lifecycle, "ensure_running", _Starts())
        ran = _javascript_runs(monkeypatch)
        worker._worker_init()
        dem = _raster(hosted, "dem.tif", 4)
        raster_id = _stored_with_rasters(dem, SESSION, dem)
        read_with = []

        def read(kind, inputs, options, isolation=None, **made_for):
            # No zygote of these tests is up to read in: the read in a
            # process of its own stands in, and fails as a raster that
            # cannot be read does. *made_for* is the account it is made for.
            read_with.append(isolation)
            raise reads.ReadFailed("the raster dem.tif could not be read")

        monkeypatch.setattr(reads, "read", read)

        status, reply = _exec_js([{"path": raster_id}])

        assert status == 200 and "the raster dem.tif could not be read" in reply["stderr"], reply
        assert "refused" not in reply, f"a read that failed for its own reason was marked as refused: {reply}"
        assert len(read_with) == 1 and read_with[0] is not None, f"not read in a process of its own: {read_with}"
        assert ran == [], "Node started"


if __name__ == "__main__":
    unittest.main()
