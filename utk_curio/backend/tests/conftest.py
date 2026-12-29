"""Root pytest conftest for the backend suite.

The very first thing this file does is set the environment variables that
wire the backend to a dedicated, wiped-clean test database — *before* any
``utk_curio.backend`` module is imported, because ``config.py`` resolves
``SQLALCHEMY_DATABASE_URI`` at class-definition time.

This keeps dev and test state separate. Every pytest invocation — unit or
E2E — starts against an empty database, and the dev
``urban_workflow.db`` file is never touched.
"""

import contextlib
import os
import shutil
import sys
from pathlib import Path

from utk_curio.common import env_flags

_REPO_ROOT = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "..", "..")
)

# ---------------------------------------------------------------------------
# Phase 1: wire env vars BEFORE any backend import.
# ---------------------------------------------------------------------------

# Two separate concerns, one variable each — never re-couple them.
#
# _TEST_WORKSPACE: where the sandbox subprocess will chdir
# (``CURIO_LAUNCH_CWD``). Workflows that read relative paths like
# ``docs/examples/data/access_score.geojson`` need this to be the repo
# root.
#
# _TEST_OWNED_DIR: the *only* directory the cleanup fixture is allowed to
# rmtree. Must be a path we exclusively own and that is gitignored — never
# the repo root, and never ``.curio/`` itself (which the dev ``curio start``
# process also writes into). Scope it to ``.curio/test/`` so test teardown
# leaves dev DuckDB / project storage / log files alone.
#
# CURIO_TEST_WORKSPACE / CURIO_E2E_USE_EXISTING let callers override the
# workspace; in those cases the caller owns its lifecycle and we don't
# clean anything up.
# Under xdist every worker attaches to its own backend+sandbox pair. Derive this
# worker's ports and state root before anything below (or any backend import)
# reads the environment. A no-op in a serial run. See shards.py.
from .shards import apply_shard_env, seed_package_catalog  # noqa: E402
from . import parts as suite_parts  # noqa: E402
apply_shard_env()

_PERSISTENT_WS = os.environ.get("CURIO_TEST_WORKSPACE")
_USE_EXISTING = env_flags.flag("CURIO_E2E_USE_EXISTING")
if _PERSISTENT_WS:
    os.makedirs(_PERSISTENT_WS, exist_ok=True)
    _TEST_WORKSPACE = os.path.abspath(_PERSISTENT_WS)
    _TEST_OWNED_DIR = None
elif _USE_EXISTING:
    _TEST_WORKSPACE = os.path.abspath(
        os.environ.get("CURIO_LAUNCH_CWD") or _REPO_ROOT
    )
    _TEST_OWNED_DIR = None
else:
    _TEST_WORKSPACE = _REPO_ROOT
    # Wipe only the test subtree at session end. ``.curio/`` is shared with
    # the dev ``curio start`` process — it holds the dev DuckDB at
    # ``.curio/data/curio_data.duckdb``, the dev project storage under
    # ``.curio/users/``, and the live ``messages.log``. A blanket rmtree of
    # ``.curio/`` would yank the dev DuckDB out from under any concurrently
    # running dev sandbox and break its cached connection.
    _TEST_OWNED_DIR = os.path.join(
        os.environ.get("CURIO_STATE_DIR") or os.path.join(_REPO_ROOT, ".curio"), "test")

# CURIO_STATE_DIR relocates ``.curio`` without moving the data root; it must
# agree with config._resolve_database_uri and user_storage.curio_root.
_STATE_DIR = os.environ.get("CURIO_STATE_DIR") or os.path.join(_TEST_WORKSPACE, ".curio")
_TEST_DB_DIR = os.path.join(_STATE_DIR, "test")
os.makedirs(_TEST_DB_DIR, exist_ok=True)

_TEST_SQLA_DB = os.path.join(_TEST_DB_DIR, "urban_workflow_test.db")

# Wipe stale files so the session always starts on an empty DB. Skip when
# attaching to an already-running backend or a caller-provided workspace —
# those own the DB lifecycle and the running backend is holding sqlite
# connections we shouldn't yank.
if _TEST_OWNED_DIR is not None:
    for _suffix in ("", "-wal", "-shm"):   # the DB and its WAL sidecars
        with contextlib.suppress(FileNotFoundError):
            os.remove(_TEST_SQLA_DB + _suffix)

os.environ["CURIO_TESTING"] = "1"
os.environ["CURIO_LAUNCH_CWD"] = _TEST_WORKSPACE
# Tests get their own DuckDB under .curio/test/data/, parallel to the
# SQLite test DB in .curio/test/. The dev sandbox keeps using
# .curio/data/, so a pytest run never clobbers dev artifacts.
os.environ.setdefault("CURIO_SHARED_DATA", os.path.join(_TEST_DB_DIR, "data"))
os.makedirs(os.environ["CURIO_SHARED_DATA"], exist_ok=True)

# The package catalog too, seeded from the committed one. It defaults to
# <repo_root>/packages,
# so a test that publishes writes into a git-tracked directory and every other
# process on the machine sees it: a publish on one stack showed up in a second
# stack's catalog listing, with nothing shared between them but this path.
os.environ.setdefault("CURIO_PACKAGES_ROOT", os.path.join(_TEST_DB_DIR, "packages"))
os.makedirs(os.environ["CURIO_PACKAGES_ROOT"], exist_ok=True)
seed_package_catalog(os.environ["CURIO_PACKAGES_ROOT"])

# Point the backend (and any subprocess that inherits this env — e.g. the
# ``curio start`` child spawned by test_frontend/fixtures.py) at the test
# DB. DATABASE_URL_TEST takes precedence inside config._resolve_database_uri
# so leave DATABASE_URL alone for code paths that still read it directly.
_default_test_url = f"sqlite:///{_TEST_SQLA_DB}"
os.environ.setdefault("DATABASE_URL_TEST", _default_test_url)
os.environ["DATABASE_URL"] = os.environ["DATABASE_URL_TEST"]


# ---------------------------------------------------------------------------
# Phase 2: imports (now safe — config.py sees the test env).
# ---------------------------------------------------------------------------

from . import netguard  # noqa: E402
from . import places  # noqa: E402
from ._support import chrome_flags  # noqa: E402
from .test_frontend.fixtures import *  # noqa: E402,F401,F403
import pytest  # noqa: E402

from utk_curio.backend.app import create_app  # noqa: E402
from utk_curio.backend.extensions import db as _db  # noqa: E402


sys.dont_write_bytecode = True
# No child Python a test starts with the tests' environment writes bytecode
# either: one that loads a shipped package's module from its sources would
# leave ``sources/__pycache__`` in the checkout, an archive member the package
# installer refuses (test_shipped_catalog.py's ``shipped_store``).
os.environ["PYTHONDONTWRITEBYTECODE"] = "1"


# ---------------------------------------------------------------------------
# Phase 3: create both schemas once, so the ``curio start`` subprocess
# (and any in-process Flask test client) boots against a ready-to-use,
# migrated-but-empty DB.
# ---------------------------------------------------------------------------

def _bootstrap_schemas() -> None:
    bootstrap_app = create_app()
    with bootstrap_app.app_context():
        _db.create_all()
        # Release the sqlite handle so curio's subprocess can os.remove the
        # test DB on Windows (POSIX unlink-while-open silently works).
        _db.session.remove()
        _db.engine.dispose()


# Under CURIO_E2E_USE_EXISTING the running backend owns the sqlite file and
# ``prepare_backend_database`` has already migrated it, so this is redundant
# even serially -- and under xdist it would run once in the controller and
# once more in every worker, all against the same file.
if not env_flags.flag("CURIO_E2E_USE_EXISTING"):
    _bootstrap_schemas()


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture(scope="session")
def browser_context_args(browser_context_args):
    """Configure browser context for all tests."""
    return {
        **browser_context_args,
    }


@pytest.fixture(autouse=True)
def _reset_computed_id_migration_guard():
    """Clear the per-process computed-id migration guard around every test.

    ``migrations._migrated_users`` is module-level state and the in-memory
    test DB restarts user ids at 1, so a stale entry from one test would
    silently skip the migration for every later test in the same process.
    """
    from utk_curio.backend.app.datasets.application import migrations

    migrations._migrated_users.clear()
    yield
    migrations._migrated_users.clear()


@pytest.fixture(autouse=True)
def _no_open_dataflow_docs(monkeypatch):
    """Start and end every test with no dataflow doc open, and none written
    by a thread of its own.

    Every backend writer of a dataflow opens its doc
    (``collaboration/dataflow_docs.py``), which stays in this process's memory
    keyed by the dataflow's id alone, and tests reuse ids (``proj-1``) across
    their own state folders: a doc left open by one test would be another
    test's, and its writing thread could write it into that test's folder.
    """
    try:
        from utk_curio.backend.app.collaboration import dataflow_docs
    except ImportError:  # a checkout without pycrdt fails its doc tests one by one
        yield
        return
    monkeypatch.setattr(dataflow_docs, "BACKGROUND", False)
    dataflow_docs.reset_for_tests()
    yield
    dataflow_docs.reset_for_tests()


#: How long an agent's chat turn may go on in a test, in seconds: its clock
#: (``policy.TURN_DEADLINE_S``, 15 minutes) passes in this time, long enough
#: for a turn that does real work, a delegate's sandbox run among it, on a
#: loaded runner.
TEST_TURN_S = 60


@pytest.fixture(autouse=True)
def _a_turn_clock_of_seconds(monkeypatch):
    """Every chat turn's clock runs fast, so its 15 minutes pass in
    :data:`TEST_TURN_S` seconds, and a turn that ends on its clock fails its
    test.

    A turn goes on until its model answers with no call (``turn_loop``, "What
    ends a turn"), so a scripted model that never answers, nor stops
    changing something, runs a turn to its clock. On the real clock that
    took a test 15 minutes and a CI step past its limit, and the test passed.
    Here such a turn ends in seconds, and the test says so. A test of the
    clock itself sets its own (``policy._turn_clock``), which this leaves to
    it: the turns that end on that clock are its own. The deadline itself,
    and the record's pin of it, stay as they are.
    """
    import time

    try:
        from utk_curio.backend.app.agents.application.turns import policy, turn_loop
    except ImportError:  # a checkout without the agents' turn clock has none to run fast
        yield
        return
    if not hasattr(policy, "_turn_clock") or not hasattr(turn_loop.AttachmentTurn, "_end"):
        yield
        return
    pace = policy.TURN_DEADLINE_S / TEST_TURN_S

    def _fast() -> float:
        return time.monotonic() * pace

    ended: list[str] = []
    end = turn_loop.AttachmentTurn._end

    def _end(turn, why, line):
        if why == "clock" and policy._turn_clock is _fast:
            ended.append(f"{turn.coord} after {turn.replies} replies")
        return end(turn, why, line)

    monkeypatch.setattr(policy, "_turn_clock", _fast)
    monkeypatch.setattr(turn_loop.AttachmentTurn, "_end", _end)
    yield
    if ended:
        pytest.fail(
            f"a chat turn ran until its clock ({', '.join(ended)}): its scripted model never "
            f"answered with no call, nor stopped changing something; script its answer",
            pytrace=False,
        )


@pytest.fixture(autouse=True)
def _no_skill_picked(monkeypatch):
    """No model is asked which skills a person's message needs, and every
    chat turn goes on as one whose pick did not answer.

    A chat turn asks its model that before its first round
    (``agents/application/skill_picks.py``), so a fake of
    ``providers.run_chat_turn``, or a stand-in for a model's server, would
    spend its first scripted reply on it. A test of the pick puts the real
    one back (``test_agents/test_skill_picks.py``'s ``picking``).
    """
    try:
        from utk_curio.backend.app.agents.application import skill_picks
    except ImportError:  # a checkout whose turns ask for no pick
        return
    monkeypatch.setattr(skill_picks, "pick", lambda config, message, run, *, before=None, usage_out=None: None)


@pytest.fixture()
def node_code_runs_as(monkeypatch):
    """``node_code_runs_as(uid)``: from then on, node code runs confined
    with the execution account *uid*, each account's as a system account of
    its own, as on a hosted Curio; with ``None``, with fork isolation and no
    execution account, as a launch on a person's own computer may run it.
    Called in a test's body, after the fixtures that install what the test
    needs. The account need not exist."""
    from utk_curio.sandbox.isolation import exec_folders

    def _as(uid):
        monkeypatch.setenv("CURIO_ISOLATION", "fork")
        monkeypatch.setattr(exec_folders, "confined_uid", lambda: uid)
    return _as


def _find_system_chrome() -> str | None:
    """Locate the system-installed Google Chrome executable.

    Playwright's ``channel='chrome'`` silently falls back to bundled
    Chromium when its registry resolution fails — we hit this on
    Windows and the bundled binary lacks WebGPU on this platform. The
    fix is to point ``executable_path`` directly at the real Chrome
    binary, bypassing channel resolution entirely.

    Returns ``None`` when Chrome is not found, in which case the
    caller falls back to bundled Chromium.
    """
    candidates: list[str] = []
    if sys.platform == "win32":
        program_files = os.environ.get("ProgramFiles", r"C:\Program Files")
        program_files_x86 = os.environ.get(
            "ProgramFiles(x86)", r"C:\Program Files (x86)"
        )
        local_app_data = os.environ.get(
            "LOCALAPPDATA", os.path.expanduser(r"~\AppData\Local")
        )
        candidates += [
            os.path.join(program_files, r"Google\Chrome\Application\chrome.exe"),
            os.path.join(program_files_x86, r"Google\Chrome\Application\chrome.exe"),
            os.path.join(local_app_data, r"Google\Chrome\Application\chrome.exe"),
        ]
    elif sys.platform == "darwin":
        candidates += [
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        ]
    else:  # Linux / CI
        candidates += [
            "/usr/bin/google-chrome",
            "/usr/bin/google-chrome-stable",
            "/usr/bin/chromium-browser",
            "/usr/bin/chromium",
            "/snap/bin/chromium",
        ]
    for path in candidates:
        if os.path.isfile(path):
            return path
    for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "chrome"):
        found = shutil.which(name)
        if found:
            return found
    return None


@pytest.fixture(scope="session")
def browser_type_launch_args(browser_type_launch_args):
    """Configure browser launch options.

    Points ``executable_path`` at the system Google Chrome instead of
    Playwright's bundled Chromium. Playwright's bundled Chromium on
    Windows ships without a working Dawn/WebGPU runtime — verified
    empirically: ``requestAdapter()`` returns null in the
    ``headless-shell`` variant, the full Chromium binary, headed
    *and* headless, with every documented flag combination
    (``--enable-unsafe-webgpu``, ``--enable-unsafe-swiftshader``,
    ``WebGPUService``, ``--use-angle=vulkan``). Real Chrome 113+ on
    the same host returns a hardware adapter immediately. The earlier
    attempt at ``channel='chrome'`` was silently ignored by Playwright
    and continued launching bundled Chromium; ``executable_path``
    bypasses channel resolution.

    Falls back to bundled Chromium when Chrome cannot be found. There is
    no WebGPU tolerance in the suite, so in that fallback the
    ``AUTK_GRAMMAR`` examples fail (their map/plot can't initialise)
    rather than silently skipping — run on a host with real Chrome. All
    GitHub-hosted runners (``ubuntu-latest`` / ``windows-latest`` /
    ``macos-latest``) have Chrome preinstalled.

    The flags depend on the platform and, on Linux, on
    ``CURIO_WEBGPU_BACKEND`` (default ``swiftshader``): ``launch_flags`` in
    ``_support/chrome_flags.py`` says which and why.
    """
    headless, base_args = chrome_flags.launch_flags(
        sys.platform,
        browser_type_launch_args.get("headless", True),
        os.environ.get("CURIO_WEBGPU_BACKEND", "swiftshader"),
    )

    launch_args = {
        **browser_type_launch_args,
        "headless": headless,
        "args": [
            *base_args,
            *browser_type_launch_args.get("args", []),
        ],
    }

    chrome_path = _find_system_chrome()
    if chrome_path:
        launch_args["executable_path"] = chrome_path

    return launch_args


def pytest_addoption(parser):
    parser.addoption(
        "--videos",
        action="store_true",
        dest="videos",
        default=False,
        help="record the walkthrough screencasts (slow; needs a browser)",
    )
    parser.addoption(
        "--live-eval",
        action="store_true",
        dest="live_eval",
        default=False,
        help=(
            "run the live-model reconstruction evaluation (memo dev/121): it "
            "calls the account's configured provider once per fixture and "
            "writes an evaluation REPORT, never a pass/fail gate. Also needs "
            "CURIO_EVAL_LIVE=1 and a running stack; never part of CI"
        ),
    )
    parser.addoption(
        "--with-examples",
        action="store_true",
        dest="examples",
        default=False,
        help=(
            "run the tests that need a stack seeded with the example dataflows "
            "(the e2e harness then boots with --with-examples, which costs real "
            "time; scripts/test.sh passes this by default)"
        ),
    )
    parser.addoption(
        "--mint-baselines",
        action="store_true",
        dest="mint_baselines",
        default=False,
        help=(
            "write a screenshot baseline where none exists, instead of failing. "
            "CI only (GITHUB_ACTIONS=true): whatever the app renders becomes the "
            "definition of correct, and only CI renders what CI compares"
        ),
    )
    parser.addoption(
        "--remint-baselines",
        action="store_true",
        dest="remint_baselines",
        default=False,
        help=(
            "compare every screenshot with its committed baseline and write the "
            "ones whose screen changed over it; a missing one is minted. CI "
            "only: dispatch the Full stack build with remint=true and review "
            "the frames on its CI report page"
        ),
    )
    parser.addoption(
        "--remint-force",
        dest="remint_force",
        default="",
        help=(
            "with --remint-baselines: comma-separated parts of baseline file "
            "names to re-mint whatever the comparison finds, for a fix known to "
            "change them by less than the re-mint's threshold"
        ),
    )
    parser.addoption(
        "--remint-gpu-kind",
        dest="remint_gpu_kind",
        default="",
        help=(
            "with --remint-baselines: <kind>:<baseline name part>,... writes "
            "those frames as baselines of that GPU kind (<name>.<kind>.png) "
            "and compares every other frame without writing it. Only on a job "
            "whose CURIO_E2E_GPU_KIND is that kind"
        ),
    )


def pytest_configure(config):
    """Arm the socket guard, add the rule of where the run is (places.py),
    and exclude the opt-in marks unless their flag was passed.

    The exclusions are composed with any ``-m`` the caller gave rather than
    assigned over it, so neither the caller's expression nor another
    exclusion is dropped.
    """
    config.addinivalue_line("markers", "video: records a screencast; needs --videos")
    config.addinivalue_line(
        "markers",
        "examples: needs a stack seeded with the examples; needs --with-examples",
    )
    config.addinivalue_line(
        "markers",
        "live_eval: calls a real model and reports on it; needs --live-eval "
        "and CURIO_EVAL_LIVE=1 (memo dev/121 — a report, not a gate)",
    )
    # Registered so a test that carries them raises no PytestUnknownMarkWarning.
    # Neither lifts the socket guard, and no flag deselects them: no test
    # reaches an outside site (``netguard``).
    config.addinivalue_line(
        "markers",
        "externalapi: lifts nothing; the socket guard refuses every outside host",
    )
    config.addinivalue_line(
        "markers",
        "contract: checks a site's recorded answer still has the shape a provider reads; "
        "lifts nothing",
    )
    # Armed for the whole run: it refuses every host but this machine's.
    netguard.install()
    config.pluginmanager.register(suite_parts.after_deselection(unit_part, unit_listing), "curio-unit-part")
    # The tests a run here cannot run (a checkout's files, the preview runner,
    # the exec-user stack, a GPU) are deselected and recorded, never skipped.
    places.register(config)
    # Imported only when a flag is passed, so an ordinary run never pays for
    # (or is broken by) importing the e2e helper module. Refused off CI.
    mint = getattr(config.option, "mint_baselines", False)
    remint = getattr(config.option, "remint_baselines", False)
    force = [part.strip() for part in (getattr(config.option, "remint_force", "") or "").split(",")]
    gpu_kind = getattr(config.option, "remint_gpu_kind", "") or ""
    if mint or remint or any(force) or gpu_kind.strip():
        from utk_curio.backend.tests.test_frontend import utils as e2e_utils

        e2e_utils.allow_baseline_writes(mint=mint, remint=remint, force=force, gpu_kind=gpu_kind)

    excluded = []
    if not config.option.videos:
        excluded.append("not video")
    if not config.option.examples:
        excluded.append("not examples")
    if not config.option.live_eval:
        excluded.append("not live_eval")
    if not excluded:
        return
    existing = getattr(config.option, "markexpr", "") or ""
    parts = ([f"({existing})"] if existing else []) + excluded
    setattr(config.option, "markexpr", " and ".join(parts))


#: Seconds per backend test file, for balancing CURIO_UNIT_PART. Refresh it
#: from a run's backend JUnit with scripts/unit_durations.py.
UNIT_DURATIONS_FILE = Path(__file__).with_name("unit_durations.json")


def unit_group_of(item) -> str:
    """The test file an item is in, dotted from this folder (test_agents.test_routes_solve).

    Read from the item's JUnit classname (parts.file_key), the way
    scripts/unit_durations.py names the files it records.
    """
    return suite_parts.file_key(suite_parts.item_address(item)[0])


def unit_part(items):
    """``CURIO_UNIT_PART=k/n`` keeps one balanced part of the backend suite.

    CI runs the backend unit suite as parts on separate CPU runner jobs, one
    test file never split across two of them (tests/parts.py). Unset, as in any
    local run, everything runs. pytest_configure registers it to select once
    every other plugin has deselected (parts.after_deselection).
    """
    value = (os.environ.get("CURIO_UNIT_PART") or "").strip()
    if not value:
        return items, []
    unit, e2e = _unit_and_e2e(items)
    kept, dropped = suite_parts.keep_part(
        unit, value, unit_group_of, unit_group_of,
        suite_parts.load_durations(UNIT_DURATIONS_FILE), "CURIO_UNIT_PART")
    return kept + e2e, dropped


def _unit_and_e2e(items):
    """The backend unit items, and the e2e ones under test_frontend/.

    The e2e suite is split its own way (CURIO_E2E_PART), so its items are left
    alone even when both are collected in one session.
    """
    e2e_dir = Path(__file__).resolve().parent / "test_frontend"
    unit, e2e = [], []
    for item in items:
        (e2e if Path(str(item.path)).resolve().is_relative_to(e2e_dir) else unit).append(item)
    return unit, e2e


def unit_listing(items):
    """Each unit job's part of the backend suite, for ``CURIO_LIST_PARTS`` (tests/parts.py).

    ``({"unit-backend-1": ..., ...}, the unit items)``, in ``BACKEND_UNIT_PARTS``
    parts split as each part splits them, or None for a session that collected
    no unit test (the e2e suite's).
    """
    unit, _ = _unit_and_e2e(items)
    if not unit:
        return None
    pieces = suite_parts.split(unit, suite_parts.BACKEND_UNIT_PARTS, unit_group_of, unit_group_of,
                               suite_parts.load_durations(UNIT_DURATIONS_FILE))
    return {f"unit-backend-{k}": piece for k, piece in enumerate(pieces, 1)}, unit


@pytest.fixture(scope="session")
def test_workspace():
    """Absolute path of the per-session test workspace.

    Inside this directory live ``.curio/test/urban_workflow_test.db`` and
    ``.curio/test/urban_workflow_test.db`` — the DB that replaces the dev
    ``urban_workflow.db`` for every backend-booting test.
    Created by the module-level bootstrap above.
    """
    return _TEST_WORKSPACE


@pytest.fixture(scope="session")
def test_db_paths(test_workspace):
    """Absolute path of the test DB file. Useful for e2e cleanup."""
    return {
        "sqla": _TEST_SQLA_DB,
        "dir": _TEST_DB_DIR,
    }


@pytest.fixture(scope="session", autouse=True)
def test_databases_cleanup(request):
    """Tear down test runtime artifacts at the end of the session.

    Only ever rmtrees ``_TEST_OWNED_DIR`` — never ``_TEST_WORKSPACE``,
    which can legitimately point at the repo root (see the workspace
    setup at the top of this file). Skipped when no owned dir was
    allocated (caller-provided workspace or existing-backend mode).
    """
    yield
    if _TEST_OWNED_DIR is not None:
        shutil.rmtree(_TEST_OWNED_DIR, ignore_errors=True)


@pytest.fixture(scope="session")
def session_app():
    """Session-scoped Flask app for E2E server orchestration (ports, etc.).

    Named ``session_app`` so it is not shadowed by function-scoped ``app``
    fixtures in ``test_projects`` / ``test_users`` (those would break
    session-scoped ``curio_servers`` if this fixture were still called
    ``app``).

    Uses the default production ``Config`` — which, because
    ``CURIO_TESTING=1`` is set in phase 1, resolves
    ``SQLALCHEMY_DATABASE_URI`` to the test URL via
    ``config._resolve_database_uri``.
    """
    application = create_app()
    # Defaults are the production ports, so CI and a plain ``pytest`` run are
    # unchanged. They are overridable because two checkouts of this repo cannot
    # otherwise run their suites at the same time -- the second one's servers
    # collide with the first one's on every port.
    backend_port = int(os.environ.get("BACKEND_PORT") or 5002)
    application.config.update(
        {
            "TESTING": True,
            "LIVESERVER_PORT": backend_port,
            "BACKEND_PORT": backend_port,
            "SANDBOX_PORT": int(os.environ.get("SANDBOX_PORT") or 2000),
            "FRONTEND_PORT": int(os.environ.get("FRONTEND_PORT") or 8080),
        }
    )
    return application


@pytest.fixture(scope="session")
def app(session_app):
    """Alias of ``session_app`` for pytest-flask (autouse ``_configure_application``).

    ``test_projects`` / ``test_users`` define a function-scoped ``app`` that
    overrides this for tests in those packages.  E2E fixtures use
    ``session_app`` directly in ``curio_servers`` so they never resolve to a
    function-scoped ``app``.
    """
    return session_app
