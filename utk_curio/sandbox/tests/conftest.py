"""Shared setup for the sandbox unit suite.

These tests drive the sandbox through ``app.test_client()``, which means they
call ``/exec`` and ``/execJs`` directly rather than through the backend. Those
routes now require the shared secret (``utk_curio/sandbox/app/auth.py``), and
the sandbox treats an unset ``CURIO_SANDBOX_TOKEN`` as "unauthenticated local
mode" precisely so this suite keeps working.

The catch is that the variable may be set in the ambient environment. It is
inside the Docker image, because docker-compose.ci.yml pins it so the host-side
Playwright tests can authenticate, and ``docker compose exec`` inherits the
container's environment. That turned every existing ``/exec`` test into a 401.

So clear it for the whole suite. Tests that are *about* authentication set it
themselves with ``mock.patch.dict``, which still works because this only
removes an inherited value rather than forcing one.

The suite also gets a store of its own (``suite_store``), as the backend
suite does, so a test never writes into the store of the Curio a developer
runs from this checkout, nor waits on its lock. A test that wants a store of
its own takes :func:`workspace`, and the helpers after it put a Python
node's rasters in it.
"""

import contextlib
import os
from pathlib import Path

import pytest

from utk_curio.backend.tests import places

_REPO_ROOT = Path(__file__).resolve().parents[3]


def suite_store(environ=os.environ):
    """The folder the sandbox suite keeps its store in, absolute.

    Without ``CURIO_SHARED_DATA`` the sandbox falls back to ``./.curio/data/``
    under ``CURIO_LAUNCH_CWD`` (``util/db.py``, ``util/parsers.py``): the store
    of the Curio started from this checkout. That Curio's sandbox keeps the
    store's write lock after it runs a node, so the suite's tests failed on
    DuckDB's "Could not set lock on file", and the rest wrote their outputs into
    the developer's store.

    This is a folder under ``.curio/test/``, the test subtree the backend
    suite keeps its own state in (moved with ``CURIO_STATE_DIR``, as there), one
    per xdist worker. Standard library only: the exec-user job loads this
    conftest on the host, with only pytest installed.
    """
    state = environ.get("CURIO_STATE_DIR") or str(_REPO_ROOT / ".curio")
    worker = environ.get("PYTEST_XDIST_WORKER", "")
    return os.path.join(state, "test", "sandbox", worker, "data")


#: The store this conftest set, so that a process can tell it from a store the
#: caller gave. xdist starts its workers from the controller after the
#: controller read this file, so each worker inherits the controller's store and
#: must replace it with its own.
SUITE_STORE_SET = "CURIO_SANDBOX_SUITE_STORE"

# Only when nobody else gave one: a value the caller gives wins, the backend
# conftest's among them when both suites run in one session, and the tests that
# set their own store still patch over this one.
if os.environ.get("CURIO_SHARED_DATA") in (None, os.environ.get(SUITE_STORE_SET)):
    os.environ["CURIO_SHARED_DATA"] = os.environ[SUITE_STORE_SET] = suite_store()


def pytest_configure(config):
    """Register ``address_space``, and the rule of where the run is (places.py).

    That rule leaves out the ``cuda`` tests unless the ``-m`` expression names
    them: they run on the GPU (``test_cuda_mlp.py``, ``test_cuda_torch.py``,
    ``test_cuda_isolated.py``, ``test_cuda_sam3.py``), which only test-gpu's
    container has, and test-gpu runs them with ``-m cuda``. It leaves out the
    tests under ``live/``, marked ``exec_user_stack``, unless
    ``CURIO_LIVE_SANDBOX_URL`` names the exec-user stack's sandbox, as on
    test-exec-user. A run deselects them, and records them beside its JUnit,
    never skips them.
    """
    config.addinivalue_line(
        "markers",
        "address_space: its isolated nodes run under the address-space cap (RLIMIT_AS), "
        "where a container's cgroups cannot hold them, whatever this one's can",
    )
    places.register(config)


@pytest.fixture(autouse=True, scope="session")
def _unauthenticated_sandbox():
    """Run the suite against the sandbox's unauthenticated local mode."""
    previous = os.environ.pop("CURIO_SANDBOX_TOKEN", None)
    try:
        yield
    finally:
        if previous is not None:
            os.environ["CURIO_SANDBOX_TOKEN"] = previous


# ---------------------------------------------------------------------------
# A store of a test's own, and a Python node's rasters in it. What these read
# is imported where it is used: this file imports the standard library only.
# ---------------------------------------------------------------------------

@pytest.fixture
def workspace(tmp_path, monkeypatch):
    """A throwaway artifact store, the idiom from test_json_artifact_writer."""
    from utk_curio.sandbox.util.db import init_db, release_connection

    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    monkeypatch.setenv("CURIO_SHARED_DATA", str(tmp_path / "data"))
    release_connection()
    init_db()
    yield tmp_path
    release_connection()


@pytest.fixture
def scratch(tmp_path):
    path = tmp_path / "scratch"
    path.mkdir(exist_ok=True)
    return path


def _raster(folder, name, width):
    """A Python node's raster: a GeoTIFF of one band, *width* cells by 2,
    each cell *width*, opened."""
    import numpy as np
    import rasterio
    from rasterio.transform import from_origin

    path = str(folder / name)
    with rasterio.open(path, "w", driver="GTiff", width=width, height=2, count=1, dtype="float32",
                       crs="EPSG:3395", transform=from_origin(0, 20, 10, 10)) as target:
        target.write(np.full((1, 2, width), width, dtype="float32"))
    return rasterio.open(path)


def _stored_with_rasters(value, session_id, *rasters):
    """*value*, which holds the open *rasters*, stored under *session_id*: its id."""
    from utk_curio.sandbox.util.parsers import save_to_duckdb

    try:
        return save_to_duckdb(value, session_id=session_id)
    finally:
        for raster in rasters:
            raster.close()


def _pool_raster(art_id, part, data):
    """A Python node's raster as a Data Pool of several sources hands it on
    (``useTableData``): its envelope, holding *data* as its ``data``, and the
    output it was read from, with its part there."""
    return {"dataType": "raster", "data": str(data), "artifact": art_id, "part": part, "layerName": "dem"}


def _rebuilt_rasters(spec, scratch):
    """The rasters the child rebuilds from *spec*, as ``(file, width,
    metadata)`` each, closed."""
    from utk_curio.sandbox.isolation import child

    rebuilt = child.rebuild_input(spec, scratch)
    try:
        return [(raster.name, raster.width, raster.__dict__.get("metadata")) for raster in rebuilt]
    finally:
        for raster in rebuilt:
            raster.close()


def _stored_bundle(element):
    """A bundle stored whole under the session "mine": a reference to a
    stored table, then *element*. Its wrapper's id."""
    import pandas as pd

    from utk_curio.sandbox.util.parsers import save_to_duckdb

    table_id = save_to_duckdb(pd.DataFrame({"b": [2]}), session_id="mine")
    return save_to_duckdb({"dataType": "outputs", "data": [{"path": table_id}, element]}, session_id="mine")


# ---------------------------------------------------------------------------
# A sandbox whose isolation is on, which reads in the children of a zygote of
# the suite's own. What they read is imported where it is used.
# ---------------------------------------------------------------------------

#: The account the CI image makes for node runs.
EXEC_ACCOUNT = "curio-exec"

#: What a zygote of the suite's own runs before it serves. Each child it forks
#: notes in ``forks.log`` the read its request asks for, None for a node run,
#: and the function of the package's tool it calls, None for anything else.
#: While ``gate`` names a count, a read's child waits, before it reads, until
#: that many reads are in their children, for up to 20 s, and then notes in
#: its file in ``gate.in`` how many it saw. Its children also know a read of
#: the kind ``probe``, which answers the process it ran in, ``{"pid": ...}``.
_READS_PRELUDE = """
import json as _json
import os as _os
import time as _time

from utk_curio.sandbox.isolation import child as _child

_FOLDER = {folder!r}
_real_main = _child.main


def _noted_main(request, *args, **kwargs):
    try:
        read = request.get("read")
        kind = read.get("kind") if isinstance(read, dict) else None
        tool = (request.get("tool") or {{}}).get("function")
        with open(_os.path.join(_FOLDER, "forks.log"), "a", encoding="utf-8") as note:
            note.write(_json.dumps({{"pid": _os.getpid(), "read": kind, "tool": tool}}) + "\\n")
        gate = _os.path.join(_FOLDER, "gate")
        if kind and _os.path.exists(gate):
            with open(gate, encoding="utf-8") as held:
                wanted = int(held.read().strip() or 0)
            folder = gate + ".in"
            _os.makedirs(folder, exist_ok=True)
            mine = _os.path.join(folder, str(_os.getpid()))
            open(mine, "w").close()
            give_up = _time.monotonic() + 20
            while len(_os.listdir(folder)) < wanted and _time.monotonic() < give_up:
                _time.sleep(0.02)
            with open(mine, "w", encoding="utf-8") as seen:
                seen.write(str(len(_os.listdir(folder))))
    except Exception:
        # A note that cannot be written leaves the child to run as it would.
        pass
    return _real_main(request, *args, **kwargs)


_child.main = _noted_main


def _probe(values, options, folder):
    return {{"pid": _os.getpid()}}, []


try:
    from utk_curio.sandbox.reads import kinds as _kinds
except ImportError:
    # A checkout without the reader has no kinds to add to.
    _kinds = None
if _kinds is not None:
    _kinds.KINDS["probe"] = _probe
"""


class ReadChildren:
    """A zygote of the suite's own that a sandbox whose isolation is on sends
    its reads to: what each child it forked was for, and a gate that holds its
    reads' children until several are in."""

    def __init__(self, folder, config, memory_limit):
        #: The sandbox's launch folder, which holds its store and the notes.
        self.folder = folder
        self.config = config
        #: What its children's memory is held by: ``node_cgroups.CGROUP`` or
        #: ``node_cgroups.ADDRESS_SPACE``.
        self.memory_limit = memory_limit

    def reads(self):
        """The kind of read each child forked so far was for, in order; node
        runs are left out."""
        return self._noted("read")

    def tools(self):
        """The function of a package's tool each child forked so far called,
        in order; node runs and reads are left out."""
        return self._noted("tool")

    def _noted(self, what):
        import json

        log = self.folder / "forks.log"
        if not log.exists():
            return []
        noted = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines() if line.strip()]
        return [entry[what] for entry in noted if entry.get(what)]

    def hold_reads_until(self, count):
        """Hold each read's child, before it reads, until *count* are in."""
        (self.folder / "gate").write_text(str(count), encoding="utf-8")

    def seen(self):
        """How many reads each held child saw in their children, sorted."""
        held = self.folder / "gate.in"
        if not held.is_dir():
            return []
        return sorted(int((held / name).read_text(encoding="utf-8") or 0) for name in os.listdir(held))


def _has_pyseccomp():
    try:
        import pyseccomp  # noqa: F401
    except Exception:  # noqa: BLE001  (an image without it starts its zygote without the filter)
        return False
    return True


def _stop_zygote(process):
    process.kill()
    process.wait(timeout=10)


def _start_read_zygote(folder, config, *, exec_user=None):
    """A zygote that serves *config*'s socket as ``lifecycle.ensure_running``
    starts one, with :data:`_READS_PRELUDE` run first, and the memory limit
    its children are held by."""
    import subprocess
    import sys

    from utk_curio.sandbox.isolation import lifecycle, node_cgroups

    memory_limit, _reason = lifecycle._choose_node_memory(None)
    command = [
        sys.executable, "-u", "-c",
        _READS_PRELUDE.format(folder=str(folder))
        + "import sys\nfrom utk_curio.sandbox.isolation import zygote\nsys.exit(zygote.main(sys.argv[1:]))\n",
        "--socket", config.socket_path,
    ]
    if exec_user:
        command += ["--exec-user", exec_user]
    if _has_pyseccomp():
        command.append("--require-seccomp")
    if memory_limit == node_cgroups.CGROUP:
        command += ["--cgroup-memory-mb", str(config.limits["memory_mb"])]
        if config.limits.get("nproc"):
            command += ["--cgroup-pids-max", str(config.limits["nproc"])]
    process = subprocess.Popen(
        command, stdout=subprocess.PIPE, stderr=None, text=True,
        env=lifecycle.zygote_environment(config.limits, memory_limit=memory_limit), start_new_session=True,
    )
    ready = False
    try:
        lifecycle._wait_for_ready(process, config.socket_path)
        ready = True
    finally:
        if not ready:
            _stop_zygote(process)
    return process, memory_limit


@contextlib.contextmanager
def _reads_in_children(folder, monkeypatch, *, exec_user=None):
    """The sandbox's isolation on, launched from *folder*, with a zygote of
    the suite's own, its store in ``folder / "data"``, four node slots and
    four read slots."""
    from utk_curio.sandbox.app import api
    from utk_curio.sandbox.isolation import runner
    from utk_curio.sandbox.util.db import init_db, release_connection

    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(folder))
    monkeypatch.setenv("CURIO_SHARED_DATA", str(folder / "data"))
    monkeypatch.setenv("CURIO_EXEC_SOCKET", str(folder / "reads-zygote.sock"))
    monkeypatch.setenv("CURIO_EXEC_TIMEOUT", "60")
    monkeypatch.setenv("CURIO_EXEC_MEMORY_MB", "256")
    monkeypatch.setenv("CURIO_EXEC_PARALLELISM", "4")
    monkeypatch.setenv("CURIO_READ_PARALLELISM", "4")
    if exec_user:
        monkeypatch.setenv("CURIO_EXEC_USER", exec_user)
    else:
        monkeypatch.delenv("CURIO_EXEC_USER", raising=False)
    release_connection()
    init_db()
    if exec_user:
        os.chmod(folder / "data", 0o711)
    config = runner.IsolationConfig.from_environment()
    process, memory_limit = _start_read_zygote(folder, config, exec_user=exec_user)
    try:
        monkeypatch.setattr(api, "_isolation_state", (runner.execute_isolated, config))
        yield ReadChildren(folder, config, memory_limit)
    finally:
        _stop_zygote(process)
        release_connection()


@pytest.fixture
def read_children(tmp_path, monkeypatch):
    """A sandbox whose isolation is on, whose zygote's children run as the
    sandbox does (:class:`ReadChildren`)."""
    with _reads_in_children(tmp_path, monkeypatch) as children:
        yield children


@pytest.fixture
def read_children_as_no_account(tmp_path_factory, monkeypatch):
    """:func:`read_children`, whose children, reads that name no account, run
    as the uid of no account (``accounts.NO_ACCOUNT``) with the execution
    account's group, in a folder whose parents that uid may pass through.
    Each of the folder and its parents that others may not pass through gets
    that right alone, up to the first they already may, and its mode back
    when the test ends. Fails, never skips, where the suite cannot start them
    so: the unit job can."""
    import pwd
    import stat

    if os.getuid() != 0:
        pytest.fail("children that run as the uid of no account need a suite that may change accounts")
    try:
        pwd.getpwnam(EXEC_ACCOUNT)
    except KeyError:
        pytest.fail(f"the {EXEC_ACCOUNT} account does not exist here; the CI image makes it")
    folder = tmp_path_factory.mktemp("reads", numbered=True)
    changed = []
    try:
        current = folder
        while str(current) != os.path.dirname(str(current)):
            mode = stat.S_IMODE(os.stat(current).st_mode)
            if mode & stat.S_IXOTH:
                break
            try:
                os.chmod(current, mode | stat.S_IXGRP | stat.S_IXOTH)
            except OSError:
                break
            changed.append((current, mode))
            current = current.parent
        with _reads_in_children(folder, monkeypatch, exec_user=EXEC_ACCOUNT) as children:
            yield children
    finally:
        for path, mode in reversed(changed):
            os.chmod(path, mode)
