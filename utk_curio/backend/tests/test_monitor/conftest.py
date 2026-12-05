"""Fixtures for the monitor suite.

Reuses the shared unit fixtures. The sandbox is stubbed by default: these tests
are about this process's payload, and a real sandbox round trip would make them
slow and dependent on a second process being up.
"""
import pytest

from utk_curio.backend.app import create_app
from utk_curio.backend.extensions import db as _db
from utk_curio.backend.tests._unit_fixtures import (  # noqa: F401
    TestConfig,
    client,
    db,
    tmp_curio,
)


@pytest.fixture()
def app():
    application = create_app(TestConfig)
    with application.app_context():
        _db.create_all()
        yield application
        _db.session.remove()
        _db.drop_all()


@pytest.fixture(autouse=True)
def clean_monitor_state(tmp_path, monkeypatch):
    """Counters and error windows are module globals, so they leak across tests.

    The histories are files in the monitor folder, so each test gets a folder
    of its own for them, and the rows the process holds unwritten, which an
    earlier test may have left, are dropped. The folder is apart from the tree
    ``state_root`` hands the storage walk, whose store counts it must not
    change.
    """
    from utk_curio.backend.app.monitor import (
        checks,
        counters,
        errors,
        history,
        llm_performance,
        open_files,
        routes,
        status,
        storage,
        usage,
    )

    histories = tmp_path / "monitor"
    monkeypatch.setattr(history, "_folder", lambda: histories)
    for module in (checks, counters, errors, llm_performance, open_files, status, storage, usage):
        module.reset()
    routes.reset_rate_limit()
    yield
    for module in (checks, counters, errors, llm_performance, open_files, status, storage, usage):
        module.reset()
    routes.reset_rate_limit()


# Captured at import, before any test has had a chance to stub it, so
# `real_sandbox_monitor` can hand back the genuine proxy rather than whatever
# the autouse stub last installed.
from utk_curio.backend.app.monitor import routes as _monitor_routes  # noqa: E402

_REAL_SANDBOX_MONITOR = _monitor_routes._sandbox_monitor


@pytest.fixture(autouse=True)
def stub_sandbox(monkeypatch):
    """Default: an unreachable sandbox, which every route must tolerate."""
    monkeypatch.setattr(_monitor_routes, "_sandbox_monitor", lambda: None)


@pytest.fixture()
def real_sandbox_monitor(stub_sandbox, monkeypatch):
    """Undo the stub so the proxy's own error handling is what runs.

    Depends on `stub_sandbox` so it is applied after it, not before.
    """
    monkeypatch.setattr(_monitor_routes, "_sandbox_monitor", _REAL_SANDBOX_MONITOR)


@pytest.fixture()
def state_root(tmp_path, monkeypatch):
    """An isolated .curio tree, resolved the way the app resolves it.

    Returns the directory the app will actually walk. Note curio_root() appends
    a `test` segment while CURIO_TESTING is set, so building the path by hand
    from CURIO_STATE_DIR would create directories the walk never visits.
    """
    from utk_curio.backend.app.common import user_storage
    from utk_curio.backend.app.monitor import storage

    monkeypatch.setenv("CURIO_STATE_DIR", str(tmp_path / "state"))
    root = user_storage.curio_root()
    root.mkdir(parents=True, exist_ok=True)
    storage.reset()
    return root
