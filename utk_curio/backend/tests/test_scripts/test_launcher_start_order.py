"""``start all --deploy`` starts a frontend that has nothing to build first.

A deploy stops the old container and starts the new one, and until a server
answers on the frontend's port the site is a blank page. The static server
needs none of the start-up checks (two pip runs, the DuckDB extension seeding)
nor the backend's database preparation, so when ``dist/`` is current it starts
first and the page, with its offline banner, is back within seconds. A local
start keeps the old order, so its page does not open on a backend that is
still starting, and a start that has to build the frontend keeps it too, so a
build never delays the backend.
"""
from __future__ import annotations

import signal
import threading
from types import SimpleNamespace

import pytest

import utk_curio.main as launcher
from utk_curio.cli import frontend_build, lifecycle, logs


class _Server:
    """A started server, running, as the launcher's watch, clean_shutdown and
    a failed check handle it."""

    def __init__(self, name):
        self.args = [name]
        self.calls = []

    def poll(self):
        return None

    def terminate(self):
        self.calls.append("terminate")

    def wait(self, timeout=None):
        return 0

    def kill(self):
        self.calls.append("kill")


def _interrupted(seconds):
    raise KeyboardInterrupt


def _start(monkeypatch, *, must_build, deploy=True, failing_check=None, server="all", seed=None,
           backend_starts=None, waits_for=None):
    """Run ``curio.py start <server>`` with every step recorded instead of done.

    *seed*, when given, is what the DuckDB extension step also does, so a test
    can see where the extensions land. *backend_starts*, when given, runs where
    the backend would start, so a test can see what it would inherit.
    *waits_for*, a list, gets the servers the examples' downloads wait for.

    Returns the order of the steps, the servers, and how main() exited.
    """
    steps = []
    servers = {name: _Server(name) for name in ("backend", "sandbox", "frontend")}
    flag = threading.Event()

    def step(name, result=None, then=None):
        def run(*args, **kwargs):
            steps.append(name)
            if name == failing_check:
                raise SystemExit(1)
            if then is not None:
                then()
            return result
        return run

    def examples_downloads(answering):
        steps.append(LAST)
        if waits_for is not None:
            waits_for.extend(answering)

    # What main() changes outside itself, each put back after the test.
    monkeypatch.setattr("sys.argv", ["curio.py", "start", server, *(["--deploy"] if deploy else [])])
    monkeypatch.setattr(logs, "verbosity", logs.verbosity)
    monkeypatch.setattr(lifecycle, "processes", [])
    monkeypatch.setattr(lifecycle, "exit_status", 0)
    monkeypatch.setattr(lifecycle, "shutdown_flag", flag)
    monkeypatch.setattr(lifecycle, "servers_stopped", threading.Event())
    monkeypatch.setattr(launcher, "signal", SimpleNamespace(
        SIGINT=signal.SIGINT, SIGTERM=signal.SIGTERM, signal=lambda *args: None,
    ))
    monkeypatch.setattr(launcher, "setup_logging", lambda server: None)
    monkeypatch.setattr(launcher, "set_environment_variables", lambda **kwargs: None)
    monkeypatch.setattr(launcher, "_require_supported_node", lambda: None)
    # Whether the frontend must build, as the launcher's gate reads it: no
    # --dev or --force-rebuild here, so the bundle's own state decides.
    monkeypatch.delenv("CURIO_DEV", raising=False)
    monkeypatch.setattr(frontend_build, "_frontend_needs_build", lambda: must_build)
    monkeypatch.setattr(frontend_build, "_frontend_tree_is_stale", lambda: False)
    monkeypatch.setattr(launcher, "_skip_dep_install", lambda: False)
    monkeypatch.setattr(launcher, "install_framework_requirements", step("framework requirements"))
    monkeypatch.setattr(launcher, "install_manifest_dependencies", step("manifest dependencies"))
    monkeypatch.setattr(launcher, "seed_duckdb_extensions", step("duckdb extensions", then=seed))
    monkeypatch.setattr(launcher, "start_backend", step("backend", servers["backend"], then=backend_starts))
    monkeypatch.setattr(launcher, "start_sandbox", step("sandbox", servers["sandbox"]))
    monkeypatch.setattr(launcher, "start_frontend", step("frontend", servers["frontend"]))
    monkeypatch.setattr(launcher, "start_example_downloads", examples_downloads)
    monkeypatch.setattr(launcher, "threading", SimpleNamespace(
        Thread=lambda **kwargs: SimpleNamespace(start=lambda: None),
    ))
    # The wait's first sleep ends the start through clean_shutdown.
    monkeypatch.setattr(lifecycle, "time", SimpleNamespace(sleep=_interrupted))

    with pytest.raises(SystemExit) as exited:
        launcher.main()
    return steps, servers, exited.value.code


CHECKS = ["framework requirements", "manifest dependencies", "duckdb extensions"]
#: Asked for once every server started, none of which waits for them.
LAST = "the examples' downloads"


def test_a_deployment_starts_its_built_frontend_before_the_checks_and_the_backend(monkeypatch):
    steps, servers, code = _start(monkeypatch, must_build=False)

    assert steps == ["frontend", *CHECKS, "backend", "sandbox", LAST]
    assert code == 0
    for name, server in servers.items():
        assert server.calls[:1] == ["terminate"], (name, server.calls)


def test_a_local_start_keeps_its_built_frontend_last(monkeypatch):
    steps, servers, code = _start(monkeypatch, must_build=False, deploy=False)

    assert steps == [*CHECKS, "backend", "sandbox", "frontend", LAST]
    assert code == 0
    for name, server in servers.items():
        assert server.calls[:1] == ["terminate"], (name, server.calls)


def test_a_frontend_that_must_build_starts_last(monkeypatch):
    steps, servers, code = _start(monkeypatch, must_build=True)

    assert steps == [*CHECKS, "backend", "sandbox", "frontend", LAST]
    assert code == 0
    for name, server in servers.items():
        assert server.calls[:1] == ["terminate"], (name, server.calls)


@pytest.mark.parametrize("server, expected", [
    ("all", [("127.0.0.1", "5002"), ("127.0.0.1", "2000")]),
    ("backend", [("127.0.0.1", "5002")]),
    ("sandbox", None),
    ("frontend", None),
])
def test_the_start_that_runs_the_backend_asks_for_what_the_examples_need(monkeypatch, server, expected):
    """Once the backend answers, which puts the examples in place, and the
    sandbox when this start runs it too, which looks through the weights'
    folder as it starts."""
    waits_for = []
    steps, _servers, code = _start(monkeypatch, must_build=False, server=server, waits_for=waits_for)

    assert code == 0
    assert steps.count(LAST) == (0 if expected is None else 1), steps
    assert waits_for == (expected or [])


def test_the_servers_start_with_the_open_files_limit_raised(monkeypatch):
    """Docker starts a container's processes at a soft limit of 1024 open files
    and macOS a terminal's at 256, and every server inherits the launcher's: the
    hosted stable backend ran out of its 1024 on 11-06. ``start`` raises it
    toward the hard limit before the first server starts."""
    resource = pytest.importorskip("resource")
    import os

    original = resource.getrlimit(resource.RLIMIT_NOFILE)
    soft, hard = original
    folder = "/proc/self/fd" if os.path.isdir("/proc/self/fd") else "/dev/fd"
    low = max(256, len(os.listdir(folder)) + 128)
    if hard != resource.RLIM_INFINITY and low >= hard:
        pytest.skip(f"the hard limit ({hard}) leaves no room to raise from {low}")
    seen = {}

    def read_the_limit():
        seen["soft"] = resource.getrlimit(resource.RLIMIT_NOFILE)[0]

    resource.setrlimit(resource.RLIMIT_NOFILE, (low, hard))
    try:
        steps, _servers, code = _start(monkeypatch, must_build=False, backend_starts=read_the_limit)
    finally:
        resource.setrlimit(resource.RLIMIT_NOFILE, original)

    assert code == 0
    assert "backend" in steps
    assert seen["soft"] > low, f"the backend would start at {seen['soft']} open files, as low as {low}"
    assert hard == resource.RLIM_INFINITY or seen["soft"] <= hard


def test_a_failed_check_stops_the_frontend_it_started_first(monkeypatch):
    steps, servers, code = _start(
        monkeypatch, must_build=False, failing_check="framework requirements",
    )

    assert steps == ["frontend", "framework requirements"]
    assert code == 1
    assert servers["frontend"].calls == ["terminate"]
    assert servers["backend"].calls == []
    assert servers["sandbox"].calls == []
