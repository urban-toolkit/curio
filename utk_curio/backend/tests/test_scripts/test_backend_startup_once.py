"""The startup work runs once a start: in the home process, and only in the
process that serves.

With several backend processes, the launcher names each (``CURIO_BACKEND_PROCESS``
of ``CURIO_BACKEND_PROCESSES``), and process 0, home, alone does the startup
work: Curio's account and the dataflows it ships, with their packages and
datasets, put in place, the shared guest, the hosted guests' copies dropped,
the agents and the packages ``--guest-packages`` names, the timers, the
monitor's history writer and its write when the process stops, the open-files
sampler, the monitor's record of the start and its sessions sampler, and the
bucket mount service's proxy and check. Each other process
does three of those pieces for itself (:data:`EVERY_PROCESS`): it writes what
it holds of the monitor's histories every minute and when it stops, into the
files every process shares, and samples its own open files. Under Werkzeug's
reloader the process the launcher started only watches the files and starts
the process that serves, which does that work.

The server module runs as the launcher runs it, ``python -m backend.server``,
up to the point where it would serve, with each piece of the startup work
replaced by a record of its call.
"""
from __future__ import annotations

import collections
import os
import runpy
from types import SimpleNamespace

import pytest

#: Each piece of the startup work, by the name the server reaches it by, with
#: what the record of its call answers.
STARTUP_WORK = {
    # create_app
    "utk_curio.backend.app.packages.seed_dev_packages": [],
    "utk_curio.backend.app.projects.tasks.start_cleanup_scheduler": None,
    "utk_curio.backend.app.runs.kept.start_prune_scheduler": None,
    # server.py, before it serves: Curio's account and its dataflows, then the
    # shared guest
    "utk_curio.backend.app.users.services.ensure_curio_account": SimpleNamespace(id=2, username="curio", is_guest=False),
    "utk_curio.backend.app.packages.service.ensure_user_packages_initialized": None,
    "utk_curio.backend.app.projects.seed.seed_example_projects": 0,
    "utk_curio.backend.app.datasets.seed.seed_example_datasets": [],
    "utk_curio.backend.app.users.services._shared_guest_user": SimpleNamespace(id=1, username="guest", is_guest=True),
    "utk_curio.backend.app.projects.visitor_copies.drop_all": 0,
    "utk_curio.backend.app.projects.services.reconcile_guest_projects": 0,
    "utk_curio.backend.app.projects.services.seed_default_agents": None,
    "utk_curio.backend.app.packages.service.add_guest_packages": [],
    # serve()
    "utk_curio.backend.app.monitor.history.write_on_stop": True,
    "utk_curio.backend.app.monitor.open_files.start_sampler": None,
    "utk_curio.backend.app.monitor.history.start_writer": True,
    "utk_curio.backend.app.monitor.usage.record_start": True,
    "utk_curio.backend.app.monitor.usage.start_sessions_sampler": True,
    "utk_curio.backend.app.discovery.service.start_bucket_mount_proxy": False,
    "utk_curio.backend.app.discovery.service.start_bucket_mount_check": False,
}

#: Every piece, once.
ONCE = {name: 1 for name in STARTUP_WORK}

#: The pieces every other process of a start of several does for itself as it
#: starts, once each: what it holds of the monitor's histories written when it
#: stops and every minute, into the files every process shares, and the hourly
#: sample of its own open files (``monitor/history.py``,
#: ``monitor/open_files.py``).
EVERY_PROCESS = {
    "utk_curio.backend.app.monitor.history.write_on_stop": 1,
    "utk_curio.backend.app.monitor.open_files.start_sampler": 1,
    "utk_curio.backend.app.monitor.history.start_writer": 1,
}


def _record(done: list, name: str, answer):
    def recorded(*args, **kwargs):
        done.append(name)
        return answer

    return recorded


@pytest.fixture()
def server_globals() -> dict:
    """The server module's globals as the last run of ``start`` left them, its
    ``app`` among them."""
    return {}


@pytest.fixture()
def start(monkeypatch, server_globals):
    """Run the server module with the environment given (None unsets a
    variable); which pieces of the startup work it did, and how often. Its
    globals are ``server_globals``."""
    from flask_socketio import SocketIO

    from utk_curio.backend import config

    done: list[str] = []
    for name, answer in STARTUP_WORK.items():
        monkeypatch.setattr(name, _record(done, name, answer))
    monkeypatch.setattr("utk_curio.backend.app.projects.services._user_dir_key", lambda user: "guest")
    # Curio's dataflows are put in place with --with-examples, and the dev
    # packages on a stack that is not production: both in scope.
    monkeypatch.setattr(config, "CURIO_SEED_EXAMPLES", True)
    monkeypatch.setattr("utk_curio.backend.app._is_dev", lambda: True)
    monkeypatch.setattr("utk_curio.backend.thread_stacks.register", lambda: True)
    monkeypatch.setattr("utk_curio.sandbox.util.duckdb_threads.release_default_connection",
                        lambda *args, **kwargs: None)
    monkeypatch.setattr(SocketIO, "run", lambda *args, **kwargs: None)

    def run(**environ) -> dict:
        for name, value in environ.items():
            if value is None:
                monkeypatch.delenv(name, raising=False)
            else:
                monkeypatch.setenv(name, value)
        done.clear()
        server_globals.clear()
        server_globals.update(runpy.run_module("utk_curio.backend.server", run_name="__main__"))
        return dict(collections.Counter(done))

    return run


def _differences(done: dict) -> str:
    missing = sorted(name for name in STARTUP_WORK if name not in done)
    twice = sorted(name for name, times in done.items() if times > 1)
    return f"missing {missing}, more than once {twice}"


def test_only_the_home_process_does_the_startup_work(start):
    home = start(CURIO_BACKEND_PROCESS=None, CURIO_BACKEND_PROCESSES=None,
                 FLASK_USE_RELOADER="0", WERKZEUG_RUN_MAIN=None)
    assert home == ONCE, f"the home process did not do each piece of the startup work once: {_differences(home)}"

    other = start(CURIO_BACKEND_PROCESS="1", CURIO_BACKEND_PROCESSES="2",
                  FLASK_USE_RELOADER="0", WERKZEUG_RUN_MAIN=None)
    assert other == EVERY_PROCESS, (
        f"backend process 1 of 2 did startup work, which is the home process's, or did not start its "
        f"monitor history writer, its write on stop and its open-files sampler once each: {other}"
    )


def test_the_home_process_of_several_starts_the_bucket_mount_proxy_where_nginx_listens(monkeypatch, start):
    """A start of several backend processes on ``--backend-host 0.0.0.0``, as
    the deploy runs: each process listens on 127.0.0.1 behind nginx, and the
    home process starts the bucket mount service's proxy on 0.0.0.0. The
    service reaches it from its own container, at ``curio:3128``
    (``docker-compose.bucket-mounts.yml``), and 127.0.0.1 in Curio's container
    is out of its reach: no source would mount, and each add of a source's
    file would fail."""
    from utk_curio.backend.tests._support.backend_group_fakes import boot

    home = boot(monkeypatch, processes=2, host="0.0.0.0").env(0)
    assert home["FLASK_BACKEND_HOST"] == "127.0.0.1", "the home process no longer listens on 127.0.0.1 behind nginx"
    hosts = []
    monkeypatch.setattr("utk_curio.backend.app.discovery.service.start_bucket_mount_proxy",
                        lambda host: hosts.append(host) or False)
    start(WERKZEUG_RUN_MAIN=None, **{name: value for name, value in home.items() if os.environ.get(name) != value})
    assert hosts == ["0.0.0.0"], (
        f"the home process of a start of several on 0.0.0.0 started the bucket mount proxy on {hosts}, "
        "out of the mount service's reach"
    )


def test_under_the_reloader_only_the_process_that_serves_does_the_startup_work(start):
    serving = start(CURIO_BACKEND_PROCESS=None, CURIO_BACKEND_PROCESSES=None,
                    FLASK_USE_RELOADER="1", WERKZEUG_RUN_MAIN="true")
    assert serving == ONCE, (
        f"the process the reloader started did not do each piece of the startup work once: {_differences(serving)}"
    )

    watching = start(CURIO_BACKEND_PROCESS=None, CURIO_BACKEND_PROCESSES=None,
                     FLASK_USE_RELOADER="1", WERKZEUG_RUN_MAIN=None)
    assert watching == {}, (
        f"the reloader's watcher, which serves nothing, did startup work: {sorted(watching)}"
    )


def test_a_start_that_is_no_test_rig_seeds_the_guest_and_has_no_testing_route(monkeypatch, tmp_path, start,
                                                                               server_globals):
    """A start without ``--testing``, as a deployment's: ``CURIO_TESTING`` unset,
    and ``CURIO_STATE_DIR`` in ``tmp_path``, since without it the state folder
    is the checkout's real ``.curio/``. It does each piece of the startup work
    once, the shared guest's package seed among them, and its app has no rule
    under ``/api/testing`` or ``/internal/testing``: ``create_app`` registers
    those only on a test rig, and a seed moved under that condition would not
    run here."""
    # The monitor's status rounds, which a start without --testing arms in this
    # process for good (monitor/status.py), are none of the startup work this
    # file counts.
    monkeypatch.setattr("utk_curio.backend.app.monitor.status.start", lambda app=None: False)
    plain = start(CURIO_TESTING=None, CURIO_DISCOVERY_FIXTURES=None, CURIO_STATE_DIR=str(tmp_path / ".curio"),
                  CURIO_BACKEND_PROCESS=None, CURIO_BACKEND_PROCESSES=None,
                  FLASK_USE_RELOADER="0", WERKZEUG_RUN_MAIN=None)
    assert plain == ONCE, (
        f"a start without --testing did not do each piece of the startup work once: {_differences(plain)}"
    )
    testing_rules = sorted(rule.rule for rule in server_globals["app"].url_map.iter_rules()
                           if rule.rule.startswith(("/api/testing", "/internal/testing")))
    assert testing_rules == [], f"a start without --testing registered the test-only routes: {testing_rules}"
