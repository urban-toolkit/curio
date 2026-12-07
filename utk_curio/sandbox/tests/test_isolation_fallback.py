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
        if sys.platform.startswith("linux"):
            self.skipTest("this asserts the *unsupported* platform path")
        with unittest.mock.patch.dict("os.environ", {"CURIO_ISOLATION": "fork",
                                                     "CURIO_NO_AUTH": "1"}):
            response = self._post()
        self.assertEqual(response.status_code, 200, response.data)
        body = response.get_json()
        self.assertEqual(body["stderr"], "")
        self.assertEqual(body["output"]["dataType"], "int")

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

#: The sandbox's token in these tests: a hosted instance always has one.
TOKEN = "hosted-runner-token"

#: The longest one request or one wait may take before its test fails, rather
#: than hangs.
WAIT = 60

#: What the refusal a run gets says, in part.
REFUSED = "could not start its isolated runner"

#: What the refusal says, in part, on a platform that cannot isolate.
CANNOT_ISOLATE = "cannot isolate node code on its platform"

#: What the monitor names a failed start of the zygote.
FAILED_START = "Could not start the execution zygote"


def _marking(mark):
    """A node's code that leaves the file *mark* behind if it runs, and
    returns 1."""
    return f"with open({str(mark)!r}, 'w') as mark:\n    mark.write('ran')\nreturn 1\n"


class _Post:
    """One POST of a node's *code* to ``/exec``, as a hosted instance's
    backend sends it, with the sandbox's token, on a thread of its own."""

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


class TestAHostedInstanceRunsNodeCodeOnlyInItsIsolatedRunner:
    """A hosted instance asks for fork isolation, and the zygote first starts
    on its first run, after the boot. When the runner cannot start, the run is
    refused, as ``/exec`` answers every failure: at 200, with why on its
    stderr. Its code does not run, and the monitor records why. The next run
    tries the start again. A local launch still runs the node in process."""

    @pytest.fixture(autouse=True)
    def hosted(self, workspace, monkeypatch):
        """A hosted instance with the sandbox's token, asking for fork
        isolation on a platform that has it, nothing resolved yet. Each test
        says how the zygote's start goes. Yields the test's folder."""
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


if __name__ == "__main__":
    unittest.main()
