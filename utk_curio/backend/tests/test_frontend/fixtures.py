import contextlib
import os
import sys
import json
import time
import secrets
import sqlite3
from pathlib import Path
import tempfile
import pytest
import subprocess
from signal import SIGINT

try:  # POSIX only; the Windows branch of _terminate_process_tree never uses it.
    from signal import SIGKILL
except ImportError:  # pragma: no cover - Windows
    SIGKILL = SIGINT
from playwright.sync_api import Page
from utk_curio.common import env_flags
from . import diagnostics, stacks
from .utils import (
    FrontendPage,
    KEEP_VEGA_VIEWS_INIT,
    debug_log,
    REPO_ROOT,
    is_port_in_use,
    wait_for_port,
    wait_for_http_ready,
    e2e_existing_servers,
    base_url,
    upload_workflow,
    seed_node_code,
    stub_login_and_enter_workflow,
    cache_bucket_collections,
    declared_bucket_collections,
    end_routes,
    stand_ins_in_place,
)
from .workflow_spec import PY_CODE_TYPES, normalize_type


# ---------------------------------------------------------------------------
# Tables truncated between E2E tests.
#
# Django's ``TestCase`` can rely on transaction rollback; in Curio we do it
# explicitly since the backend is a real subprocess that holds its own
# SQLAlchemy connections against the shared sqlite file.
# ---------------------------------------------------------------------------

# Test classes that own a class-scoped browser session and must NOT have the DB
# truncated between their methods (see ``_clean_db``).
_SHARED_SESSION_CLASSES = (
    "TestWorkflowCanvas",
    "TestAgentChatGallery",
    # The stress tour signs one account up in its first chapter and keeps
    # using it for the other five; a truncation between chapters would
    # invalidate the session token the browser is still holding.
    "TestCurioStressTour",
    # dev/121: each reconstruction class holds one class-scoped session and
    # stubs its own project per test; truncating between methods would
    # invalidate the token the browser is still holding.
    "TestPaletteShowsWhatWasProvisioned",
    "TestThePlansCard",
    "TestSolveProgressAndReconnection",
    # #662: the scripted Dataflow Builder's two-scenario build stubs its
    # account in a class-scoped session, as the reconstruction classes do.
    "TestTheDataflowBuilderBuildsTwoScenarios",
    # The browser stress tier stubs several accounts up front and drives them
    # all from one test; truncating would log every one of them out.
    "TestBrowserStressTier",
)

_SQLA_MUTABLE_TABLES = (
    "exec_cache_entry",
    "dataflow_run_step",
    "dataflow_run",
    # What a test's runs kept on one of Curio's dataflows, which stay.
    "kept_step_output",
    "project_editor",
    "project",
    "auth_attempt",
    "user_session",
    "user",
)


def _terminate_process_tree(process: "subprocess.Popen", *, timeout: float = 10.0) -> None:
    """Kill *process* and every descendant it spawned.

    ``curio.py start`` is only a supervisor: it spawns ``backend.server``,
    ``sandbox.server`` and an ``npm``->``cmd``->``webpack`` chain as separate
    processes. Terminating the supervisor alone orphans all of them, and on
    Windows ``Popen.terminate()`` is ``TerminateProcess``, so the supervisor's
    own cleanup never runs either. The orphaned backend and sandbox keep the
    test SQLite file open, which makes the *next* run die at conftest import
    with ``PermissionError: [WinError 32]`` before collecting a single test.

    Order matters: the tree is walked via parent-PID links, so the root has to
    still be alive when we ask. Kill the tree first, then reap the root.

    No early return when the root has already exited. A supervisor that died on
    its own - or was killed without its cleanup running - leaves exactly the
    children this function exists to remove, and returning early because the
    root is gone skips them. ``taskkill`` on a dead pid just answers 128, and
    the POSIX branch's ``getpgid`` raises ``ProcessLookupError``, which is
    already handled.
    """
    if sys.platform == "win32":
        # /T = tree, /F = force. Returns 128 when the pid is already gone,
        # which is fine - we only care that nothing survives.
        subprocess.run(
            ["taskkill", "/PID", str(process.pid), "/T", "/F"],
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    else:
        # The child was started with start_new_session=True, so it leads its
        # own process group and one signal reaches every descendant.
        try:
            os.killpg(os.getpgid(process.pid), SIGINT)
            process.wait(timeout=timeout / 2)
        except (ProcessLookupError, PermissionError):
            pass  # nothing left to signal; the root is reaped below
        except subprocess.TimeoutExpired:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(os.getpgid(process.pid), SIGKILL)

    # Reap the root itself so it doesn't linger as a zombie.
    try:
        process.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        process.kill()
        with contextlib.suppress(subprocess.TimeoutExpired):
            process.wait(timeout=5)


def _free_port(port: int, *, raise_on_failure: bool, total_timeout: float = 10.0) -> None:
    """Free *port* via ``npx kill-port``, polling until it actually releases.

    Replaces a fire-and-forget ``subprocess.run`` that swallowed exit codes
    and didn't re-check the port. Without this:

    - A failed ``npx`` (no network on first run, kill-port not installed,
      owning process not killable by this user) silently moved on, so the
      next ``wait_for_port`` just sat at its timeout with no clue why.
    - On Windows the OS handle release can lag a few hundred ms after
      ``kill-port`` returns; jumping straight to ``Popen`` made
      ``curio start`` occasionally crash with EADDRINUSE.

    ``raise_on_failure=True`` for setup (we need the port free or the run
    can't start). ``False`` for teardown (best-effort cleanup; the next
    setup pass will retry).
    """
    if not is_port_in_use(port):
        return

    if sys.platform == "win32":
        # A STRING, not a one-element list: with shell=True on Windows,
        # subprocess runs list2cmdline() first, which quotes the whole
        # thing into a single token - cmd.exe then reports
        # '"npx kill-port 5002"' is not recognized. The port was never
        # freed, so setup always failed hard whenever one was occupied.
        cmd: "list | str" = f"npx kill-port {port}"
        shell = True
    else:
        cmd = ["npx", "kill-port", str(port)]
        shell = False

    try:
        result = subprocess.run(
            cmd, capture_output=True, text=True, timeout=30, shell=shell,
        )
    except subprocess.TimeoutExpired as e:
        if raise_on_failure:
            raise RuntimeError(
                f"npx kill-port {port} timed out after 30s: {e}"
            )
        return

    deadline = time.time() + total_timeout
    while time.time() < deadline:
        if not is_port_in_use(port):
            return
        time.sleep(0.25)

    if raise_on_failure:
        raise RuntimeError(
            f"Port {port} still in use {total_timeout}s after "
            f"npx kill-port (exit={result.returncode}). "
            f"stdout={result.stdout.strip()[:500]!r} "
            f"stderr={result.stderr.strip()[:500]!r}"
        )


def _curios_id(conn) -> int | None:
    """The id of Curio's own account in the sqlite file *conn* opened, by its
    marker (``users/repositories.curio_account``), or None with none."""
    from utk_curio.backend.app.users.models import CURIO_TYPE

    try:
        found = conn.execute(
            'SELECT id FROM "user" WHERE type = ? AND password_hash IS NULL AND NOT is_guest ORDER BY id', (CURIO_TYPE,),
        ).fetchone()
    except sqlite3.OperationalError:
        # No such table yet, or not with an account's columns.
        return None
    return found[0] if found else None


def _truncate_sqlite(db_path: str, tables: tuple) -> int | None:
    """Delete all rows from *tables* in the sqlite file at *db_path*, but for
    Curio's own account and the dataflows it ships, which the stack's start
    made and ``/api/testing/reset-db`` leaves in place too; that account's id,
    or None with none.

    Silently skips a missing file or a missing table so the fixture stays
    resilient to partially-bootstrapped DBs.
    """
    from utk_curio.backend.app.projects.seed import shipped_sources

    if not os.path.isfile(db_path):
        return None
    conn = sqlite3.connect(db_path)
    try:
        conn.execute("PRAGMA foreign_keys = OFF")
        curios = _curios_id(conn)
        stays = {}
        if curios is not None:
            ids = sorted(shipped_sources())
            stays = {
                "user": ("id = ?", (curios,)),
                # A stand-in a test gave it goes.
                "project": (f"user_id = ? AND id IN ({', '.join('?' * len(ids))})", (curios, *ids)),
            }
        for table in tables:
            which, values = stays.get(table, ("0", ()))
            try:
                conn.execute(f'DELETE FROM "{table}" WHERE NOT ({which})', values)
            except sqlite3.OperationalError:
                # Table doesn't exist yet (e.g. fresh session, pre-migration)
                continue
        conn.commit()
        return curios
    finally:
        conn.close()


def _clear_test_stores(keep: int | None) -> None:
    """Delete the per-user files the truncate above would otherwise orphan,
    but those of the account *keep* and of the dataflows it ships, whose rows
    it left.

    The same call ``/api/testing/reset-db`` makes; it refuses any root that is
    not ``.curio/test/``. Best-effort: a store that cannot be removed must not
    fail the test that was about to run, and the next boot rewrites it anyway.
    """
    from utk_curio.backend.app.projects.seed import shipped_sources

    try:
        from utk_curio.backend.app.common.user_storage import clear_test_stores

        clear_test_stores(*(() if keep is None else (str(keep), shipped_sources())))
    except Exception as exc:  # pragma: no cover - diagnostics only
        print(f"[fixtures] could not clear test user stores: {exc}")


# ---------------------------------------------------------------------------
# Session-scoped fixtures – shared across all tests
# ---------------------------------------------------------------------------

@pytest.fixture(scope="session")
def repo_root():
    """Session-scoped fixture exposing the repository root path.

    Wraps the module-level ``REPO_ROOT`` constant so that test functions
    and other fixtures can receive it via dependency injection.
    """
    return REPO_ROOT


def _check_the_stack(backend_url: str) -> None:
    """Fail, before any test uses it, a stack that is not the kind
    ``CURIO_E2E_STACK`` declares: accounts on or off, the projects page on or
    off, and with accounts, guest sign-in on (stacks.py)."""
    problem = stacks.stack_problem(stacks.public_config(backend_url), stacks.kind(), backend_url)
    if problem:
        pytest.fail(f"The e2e stack at {backend_url} is not the kind this run declares: {problem}.",
                    pytrace=False)


def _sign_in_and_project_args(env, stack: str) -> list[str]:
    """What ``curio start`` is told of sign-in and projects for the stack
    *stack* (``stacks.kind()``), started with the environment *env*:
    ``--deploy`` and ``--testing`` unless ``CURIO_NO_AUTH`` is on or the stack
    has no accounts, and ``--no-project`` where ``CURIO_NO_PROJECT`` is on or
    the stack has no project. Each flag is on for ``1``, ``true``, ``yes``
    or ``on`` as written, and off for every other word and unset, as it
    always was here: a word the backend's rule takes for on in another case
    or with spaces around it (``env_flags.flag``), ``TRUE`` among them, does
    not turn it on."""
    # The E2E suite exercises the real signup / signin / guest flows, so the
    # backend must run with user auth enabled. ``curio.py start`` defaults to
    # ``CURIO_NO_AUTH=1`` (auto-guest mode, no login UI), which would send the
    # browser straight to ``/projects`` and make every auth-gated test time
    # out looking for ``Sign in`` / ``Create an account`` / ``Continue as
    # Guest``. ``--deploy`` flips ``CURIO_NO_AUTH=0`` so the login UI renders;
    # tests that opt out (e.g. ``test_frontend_server``) branch on
    # ``auth_enabled_env()`` and will follow the no-auth path only when the
    # caller sets ``CURIO_NO_AUTH=1`` in the pytest process env as well.
    # A run that declares a stack without accounts (CURIO_E2E_STACK, stacks.py)
    # gets one too.
    args: list[str] = []
    if env.get("CURIO_NO_AUTH", "0") not in ("1", "true", "yes", "on") and stack == "":
        args.append("--deploy")
        # Says out loud what this stack is. It puts the child on the test DB
        # and mounts /api/testing/*, both of which the suite depends on, and
        # it is the exemption that lets --deploy run without isolation -- on
        # a developer's macOS laptop there is none to be had, and without it
        # the child would refuse to start.
        args.append("--testing")
    if env.get("CURIO_NO_PROJECT", "0") in ("1", "true", "yes", "on") or stack == "no-project":
        args.append("--no-project")
    return args


@pytest.fixture(scope="session")
def curio_servers(session_app, request):
    """Start all Curio servers (backend, sandbox, frontend) together via curio start.
    curio start gets --backend-url for the backend it starts, so the app reaches that API.
    Set CURIO_E2E_USE_EXISTING=1 to use already-running servers (e.g. in CI with docker compose).

    Either way, once the servers answer, the stack must be the kind
    ``CURIO_E2E_STACK`` declares (stacks.py), or every test that needs them
    fails saying what to set.
    """
    if env_flags.flag("CURIO_E2E_USE_EXISTING"):
        servers = e2e_existing_servers()
        _check_the_stack(base_url(servers, "backend_port"))
        yield servers
        return

    backend_port = int(session_app.config["BACKEND_PORT"])
    sandbox_port = int(session_app.config["SANDBOX_PORT"])
    frontend_port = int(session_app.config["FRONTEND_PORT"])

    for port in (backend_port, sandbox_port, frontend_port):
        _free_port(port, raise_on_failure=True)

    env = os.environ.copy()
    env["FLASK_ENV"] = "testing"
    env["SECRET_KEY"] = "mysecretkey"
    env["CURIO_DEV"] = "1"
    # Disable Werkzeug's auto-reloader for the test session. Its watchdog
    # winapi threads pair badly with GDAL/rasterio/zip C extensions on
    # Windows and eventually corrupt the sandbox's GIL state mid-/exec
    # (Fatal Python error: PyEval_SaveThread ... GIL is released). The
    # reloader is also responsible for the spurious ~15 mid-test restarts
    # visible in .curio/messages.log. Dev workflow (`python curio.py start`)
    # leaves this unset, so hot-reload still applies there.
    env["FLASK_USE_RELOADER"] = "0"
    env["PORT"] = str(frontend_port)
    env["DONT_REWRITE_URLS"] = "false"
    env["CURIO_NO_OPEN"] = "1"
    # The backend child uses the dedicated test DB (a fixture of
    # tests/conftest.py wipes and bootstraps it once a run): CURIO_TESTING,
    # CURIO_LAUNCH_CWD, CURIO_SHARED_DATA, CURIO_PACKAGES_ROOT, DATABASE_URL
    # and DATABASE_URL_TEST reach it as they are, CI's among them, through the
    # copy of the environment above; nothing here sets them.

    # The sandbox's code-execution routes require a shared secret
    # (utk_curio/sandbox/app/auth.py). `curio start` would mint one into the
    # child's environment only, which this pytest process could not then read.
    # A couple of tests call the sandbox directly (test_alive,
    # test_library_install_integration), so pin it here instead and publish it
    # via os.environ for the `sandbox_auth_headers` fixture.
    # utk_curio/cli/environment.py honours a pre-set value.
    sandbox_token = os.environ.get("CURIO_SANDBOX_TOKEN") or secrets.token_urlsafe(32)
    os.environ["CURIO_SANDBOX_TOKEN"] = sandbox_token
    env["CURIO_SANDBOX_TOKEN"] = sandbox_token

    extra_args = _sign_in_and_project_args(env, stacks.kind())
    # Saving a node's output to the Data Catalog is opt-in per node by default
    # (#180). Several tests here are ABOUT that save - test_dataset_palette,
    # test_dataset_lineage_e2e, test_dataset_export all expect a computed dataset
    # to exist after a run - so the suite turns it on deployment-wide rather than
    # flipping a toggle in each. Stated explicitly rather than inherited, so a
    # future change to the default cannot silently empty those tests.
    # test_computed_json_output_e2e.py deliberately does NOT rely on this: it
    # flips the per-node toggle in the UI, because "the user turned it on" is the
    # scenario #180 reports.
    # An env var, not a flag: this only seeds a per-node UI toggle, so curio.py
    # deliberately has no argument for it and reads the environment instead.
    env["CURIO_DEFAULT_SAVE_NODE_OUTPUT"] = "1"
    # Point the Discovery Catalog at the recorded portal corpus, so the e2e
    # stack answers portal searches and downloads from disk.
    #
    # This is what lets the Discovery Catalog specs drive the REAL backend - routes,
    # providers, format detection, the download, the hand-off into the Data
    # Catalog - while opening no socket. Stubbing at ``page.route`` instead
    # would test the page against a fiction and leave every one of those
    # layers uncovered in e2e, which is where they actually meet.
    #
    # Honoured only because the harness also passes ``--testing``: the
    # transport refuses a fixture corpus in any process that is not a test rig
    # (see discovery/infrastructure/transport.py::build_transport).
    env["CURIO_DISCOVERY_FIXTURES"] = str(
        Path(__file__).resolve().parents[1] / "test_discovery" / "fixtures"
    )
    # The examples are what #200 was about, and the gap that let it through:
    # this harness launched with ``--deploy`` but never ``--with-examples``, so
    # the one configuration where the gallery came up empty was the one
    # configuration never tested. Opt-in rather than always-on because seeding
    # eleven dataflows (and provisioning the datasets they reference) costs
    # real time on every boot, and only the tests that read the gallery need it.
    # A pytest flag, not another CURIO_* env var: --videos and --live-eval already
    # set the convention (see tests/conftest.py), and the env var this replaced
    # was never exported by scripts/test.sh or CI - so the one suite written to
    # catch #200 skipped in every ordinary run.
    if request.config.getoption("examples", default=False):
        extra_args.append("--with-examples")
    # Replay the whole e2e suite against isolated node execution by setting
    # CURIO_E2E_ISOLATION=fork. Off by default, and deliberately so: turning it
    # on for every run would make an unrelated failure look like an isolation
    # bug. Pair it with CURIO_E2E_EXEC_USER on a host that has an unprivileged
    # account.
    #
    # Passed through the child's environment rather than as flags: isolation
    # has no CLI flag any more. It is CURIO_ISOLATION/CURIO_EXEC_USER that the
    # launcher reads, and a separate CURIO_E2E_* name keeps a developer's own
    # CURIO_ISOLATION from silently steering the harness.
    _e2e_isolation = os.environ.get("CURIO_E2E_ISOLATION", "").strip()
    if _e2e_isolation:
        env["CURIO_ISOLATION"] = _e2e_isolation
        env["CURIO_EXEC_USER"] = os.environ.get("CURIO_E2E_EXEC_USER", "").strip()
    else:
        # env is a copy of the developer's shell, and the launcher honours a
        # pre-set CURIO_ISOLATION. Clear it so the harness boots the same way
        # for everyone rather than inheriting whatever is exported locally.
        env.pop("CURIO_ISOLATION", None)
        env.pop("CURIO_EXEC_USER", None)

    # Discard child stdout/stderr: PIPE deadlocks the subprocess once the
    # buffer fills, and a file in the repo trips webpack-dev-server's
    # watcher. Full output is in $CURIO_LAUNCH_CWD/.curio/messages.log.
    # Own process group / session so teardown can take down the whole server
    # tree in one shot (see _terminate_process_tree).
    if sys.platform == "win32":
        spawn_kwargs = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
    else:
        spawn_kwargs = {"start_new_session": True}

    process = subprocess.Popen(
        [
            "python", "curio.py", "start",
            "--backend-port", str(backend_port),
            "--backend-url", f"http://127.0.0.1:{backend_port}",
            "--sandbox-port", str(sandbox_port),
            # Passed explicitly, like the other two. Without it ``curio.py
            # start`` falls back to its own default of 8080 - and
            # ``start_frontend`` both ``_kill_port``s and binds whatever port it
            # was given. So a run configured onto a free FRONTEND_PORT still
            # killed whatever held 8080 and then served there, while the
            # readiness gate below waited on the port nobody was listening on.
            # Invisible at the default port, where the two agree; fatal to
            # running two stacks side by side, which is the only reason to set
            # FRONTEND_PORT at all.
            "--frontend-port", str(frontend_port),
            *extra_args,
        ],
        cwd=REPO_ROOT,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.STDOUT,
        **spawn_kwargs,
    )

    def shutdown():
        # Let any in-flight request finish before pulling the rug out.
        time.sleep(2)
        _terminate_process_tree(process)
        # Backstop only: the tree kill should already have released these. A
        # port still held here means something escaped the tree (e.g. a
        # detached webpack respawn), so sweep it rather than leave the next
        # run to fail at wait_for_port.
        for port in (backend_port, sandbox_port, frontend_port):
            _free_port(port, raise_on_failure=False)
        for port in (backend_port, sandbox_port, frontend_port):
            if is_port_in_use(port):
                debug_log(
                    "fixtures.py:curio_servers.shutdown",
                    "port still in use after teardown",
                    {"port": port},
                )

    # Registered IMMEDIATELY after Popen, BEFORE the readiness gates below.
    #
    # This used to sit after them, and that leaked the whole stack whenever one
    # failed: the gates allow up to ~6.5 minutes between the spawn and this
    # line, and any timeout raised out of the fixture with nothing registered to
    # kill what had already started. The orphans keep 5002/2000/8080 and the
    # test sqlite file, so the damage lands on the NEXT run - which dies at
    # conftest import with ``PermissionError: [WinError 32]`` before collecting
    # a test, or sails through ``wait_for_port`` because a stale process is
    # answering on the port it is waiting for.
    #
    # A slow cold start is exactly when a gate trips, so the failure mode
    # clustered on the machines least able to absorb it.
    request.addfinalizer(shutdown)

    # Cold-start budget: backend/sandbox imports + webpack compile can easily
    # exceed the previous 40/45/90s timeouts on Windows.
    wait_for_port(backend_port, timeout=90.0)
    wait_for_port(sandbox_port, timeout=120.0)
    wait_for_port(frontend_port, timeout=180.0)

    # Ensure backend and sandbox respond to /live before tests run
    host = "127.0.0.1"
    wait_for_http_ready(f"http://{host}:{backend_port}", timeout=15.0)
    wait_for_http_ready(f"http://{host}:{sandbox_port}", timeout=15.0)
    _check_the_stack(f"http://{host}:{backend_port}")

    yield {
        "backend_port": backend_port,
        "sandbox_port": sandbox_port,
        "frontend_port": frontend_port,
        "_host": "127.0.0.1",
    }


@pytest.fixture(scope="session")
def current_server(curio_servers):
    """Backend URL (servers already started by curio_servers or existing stack)."""
    yield base_url(curio_servers, "backend_port")


@pytest.fixture(scope="session")
def sandbox_server(curio_servers):
    """Sandbox URL (servers already started by curio_servers or existing stack)."""
    yield base_url(curio_servers, "sandbox_port")


@pytest.fixture(scope="session")
def sandbox_auth_headers(curio_servers):
    """Headers proving to the sandbox that we may call its guarded routes.

    ``/exec``, ``/execJs``, ``/get`` and ``/install`` require the shared secret
    (utk_curio/sandbox/app/auth.py). ``curio_servers`` pins it into os.environ
    when it starts the stack; under ``CURIO_E2E_USE_EXISTING`` the workflow
    exports the same value the container was given. Empty dict when unset, so
    an unauthenticated local sandbox still works.
    """
    from .utils import sandbox_auth_header

    return sandbox_auth_header()


@pytest.fixture(scope="session")
def frontend_server(curio_servers):
    """Frontend URL (servers already started by curio_servers or existing stack)."""
    url = base_url(curio_servers, "frontend_port")
    debug_log(
        "fixtures.py:frontend_server",
        "Frontend server URL resolved",
        {"url": url, "curio_servers": {k: v for k, v in curio_servers.items()}},
        "H2",
    )
    yield url


@pytest.fixture()
def app_frontend(frontend_server, page: Page):
    return FrontendPage(frontend_server, page)


def _reset_db_via_http(backend_url: str) -> None:
    """POST to ``/api/testing/reset-db`` so the *running* backend truncates
    its own mutable tables.  Used when ``CURIO_E2E_USE_EXISTING=1`` because
    the pytest process may not share the same sqlite file as the backend.

    The reset first waits, up to ``RESET_WAIT_SECONDS``, for the requests the
    last test's page left running, so the timeout covers that wait too.

    A reset that did not reset (a run of the last test still going) fails the
    test with the backend's reason: the run and the nodes it runs.
    """
    from urllib.error import HTTPError
    from urllib.request import Request, urlopen
    import json as _json

    from utk_curio.backend.app.testing.in_flight import RESET_WAIT_SECONDS

    req = Request(
        f"{backend_url}/api/testing/reset-db",
        data=_json.dumps({}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urlopen(req, timeout=RESET_WAIT_SECONDS + 30) as resp:  # noqa: S310
            resp.read()
    except HTTPError as exc:
        reason = exc.read().decode("utf-8", "replace")[:2000]
        raise RuntimeError(f"reset-db answered {exc.code}: {reason}") from exc


def _e2e_backend_base_url() -> str:
    """Backend base URL when attaching to an existing stack (no fixtures).

    Must match ``e2e_existing_servers`` / ``CURIO_E2E_*`` env vars so
    ``e2e_clean_db`` does not depend on ``current_server`` (which would
    force session ``app`` resolution and clash with package-local ``app``).
    """
    host = os.environ.get("CURIO_E2E_HOST", "127.0.0.1")
    port = int(os.environ.get("CURIO_E2E_BACKEND_PORT", "5002"))
    return f"http://{host}:{port}"


def skips_the_reset(cls, fixturenames) -> bool:
    """Whether a test keeps the database the test before it left (see ``_clean_db``).

    True for the classes that hold a class-scoped browser session
    (``loaded_workflow`` / ``workflow_page``), so their tests share one
    DB-backed session and canvas, and for the classes in
    ``_SHARED_SESSION_CLASSES``. ``runner_split.part_key`` asks the same
    question: a test that gets the reset can run in any CI part on its own.
    """
    if cls and cls.__name__ in _SHARED_SESSION_CLASSES:
        return True
    return "loaded_workflow" in fixturenames or "workflow_page" in fixturenames


def _clean_db(request, test_db_paths) -> None:
    """Truncate mutable tables in the backend's DB.

    When ``CURIO_E2E_USE_EXISTING=1`` the backend may use a different sqlite
    file than the one ``conftest.py`` resolved, so we call
    ``/api/testing/reset-db`` over HTTP instead of touching the file directly.

    Skipped for the classes that hold a class-scoped browser session
    (``loaded_workflow`` / ``workflow_page``) so their tests share one
    DB-backed session and canvas; a reset between methods would invalidate the
    stub user's token while the browser still holds the cookie, and the File
    menu never appears. ``TestAgentChatGallery`` is in that set for the same
    reason: it logs in once and runs one parameter per built-in agent.

    We skip by class name as well as ``fixturenames`` because some pytest
    versions/paths do not list indirect fixtures in ``request.fixturenames``
    early enough for autouse ordering.
    """
    if skips_the_reset(getattr(request, "cls", None), request.fixturenames):
        return
    if env_flags.flag("CURIO_E2E_USE_EXISTING"):
        _reset_db_via_http(_e2e_backend_base_url())
    else:
        curios = _truncate_sqlite(test_db_paths["sqla"], _SQLA_MUTABLE_TABLES)
        # The same clear ``/api/testing/reset-db`` does above, and for the same
        # reason: truncating ``user`` frees ids that SQLite reissues from 1, so
        # a store left on disk is handed to the next account a test creates
        # (#308). Done on the files rather than over HTTP because this fixture
        # also runs before the stack is up.
        _clear_test_stores(curios)


@pytest.fixture(scope="session")
def workflow_files():
    """Session-scoped fixture exposing the list of workflow file paths."""
    from .conftest import load_workflow_files_from_folder
    return load_workflow_files_from_folder()


# ---------------------------------------------------------------------------
# Class-scoped fixtures – one browser page per parametrized workflow
# ---------------------------------------------------------------------------

VIEWPORT = {"width": 1280, "height": 720}

@pytest.fixture(scope="class")
def workflow_page(browser):
    """Class-scoped page: one browser tab shared by every test method.

    Attaches ``console`` and ``pageerror`` listeners that append to
    ``page._curio_browser_log``. autkBehaviorFactory's catch block stores
    the autk error message into React state but never calls
    ``console.error``, so without these listeners the JS-side reason for
    an AUTK Error badge is invisible to pytest. test_workflows.py reads
    the captured list when it sees an AUTK Error (and dumps it to disk
    next to ``*_actual.png``).
    """
    context = browser.new_context(viewport=VIEWPORT)
    # With CURIO_E2E_TRACE=1, record a trace; each test cuts a chunk from it,
    # kept only when the test fails (see diagnostics.py).
    diagnostics.start_tracing(context)
    page = context.new_page()
    # Every Vega view is kept from the page's start, so the checks of what a
    # chart drew read it through its view (assert_vega_titles_whole).
    page.add_init_script(KEEP_VEGA_VIEWS_INIT)
    page._curio_browser_log = []  # type: ignore[attr-defined]

    def _on_console(msg):
        try:
            location = msg.location
        except Exception:
            location = {}
        page._curio_browser_log.append({  # type: ignore[attr-defined]
            "kind": "console",
            "type": msg.type,
            "text": msg.text,
            "location": location,
        })

    def _on_pageerror(exc):
        page._curio_browser_log.append({  # type: ignore[attr-defined]
            "kind": "pageerror",
            "message": str(exc),
        })

    page.on("console", _on_console)
    page.on("pageerror", _on_pageerror)

    debug_log(
        "fixtures.py:workflow_page",
        "Page created",
        {"page_url": str(page.url), "page_is_closed": page.is_closed()},
        "H3",
    )
    yield page
    diagnostics.stop_tracing(context)
    page.close()
    context.close()


@pytest.fixture(scope="class")
def workflow_frontend(frontend_server, workflow_page):
    """Class-scoped FrontendPage wrapper."""
    debug_log(
        "fixtures.py:workflow_frontend",
        "Creating workflow_frontend",
        {
            "frontend_server": frontend_server,
            "page_url": str(workflow_page.url),
            "page_is_closed": workflow_page.is_closed(),
        },
        "H2,H3",
    )
    return FrontendPage(frontend_server, workflow_page)


def _workflow_test_username(workflow_file: str) -> str:
    """Derive a deterministic, valid username (3-32 ``[a-zA-Z0-9_]``) from a
    workflow filename so every parametrized ``TestWorkflowCanvas`` instance
    signs up as its own user.

    Uses a short hash suffix so long/unicode filenames still fit the
    ``USERNAME_RE`` constraint enforced by ``app/users/schemas.py``.
    """
    import hashlib
    import re as _re

    stem = os.path.splitext(os.path.basename(workflow_file))[0]
    slug = _re.sub(r"[^a-zA-Z0-9_]+", "_", stem).strip("_") or "wf"
    slug = slug[:20]
    digest = hashlib.sha1(workflow_file.encode("utf-8")).hexdigest()[:8]
    return f"wf_{slug}_{digest}"


@pytest.fixture(scope="class")
def loaded_workflow(
    request, workflow_frontend, workflow_page, current_server,
):
    """Stub a fresh user in the DB, open a new workflow canvas, upload the
    workflow JSON once, and expose spec + page to the class.

    Every workflow/project route is gated by ``RequireAuth`` in the SPA, so
    the class-scoped browser must authenticate before it can reach the
    ReactFlow canvas. Instead of driving the signup form (slow and
    brittle), we use DB stubs: ``/api/testing/stub-login`` creates the user
    and issues a session token, and
    :func:`stub_login_and_enter_new_workflow` installs it as the
    ``session_token`` cookie on the Playwright context before navigating
    into a fresh workflow canvas. A deterministic username derived from
    the workflow filename keeps each parametrized class isolated even
    though ``e2e_clean_db`` does not truncate between the test methods of
    a single workflow class.

    The uploaded JSON has deterministic random seeds injected into every
    node's code so that browser-side execution matches the programmatic
    expected-data generation (see ``execute_workflow_programmatically``).
    The original *spec* (un-seeded) is kept for content assertions — they
    use a substring check so the seed prefix doesn't break them.

    What the dataflow reads that CI lacks is put in place first, for the
    class (``utils/stand_ins.py``): the files of a committed bucket
    collection it declares, cached for the user; a stand-in for a model
    package it declares whose weights download on first use, planted as
    fetched and taken out after the class; and of a photo it declares, the map
    tiles its nodes read, planted and taken out as well, and the photo's
    service, answered in the page.
    """
    from .workflow_spec import parse_workflow

    workflow_file = request.param
    spec = parse_workflow(workflow_file)

    # Build a seeded copy of the workflow JSON for the browser upload.
    # Force UTF-8 — without it, Windows opens in cp1252 and mangles any
    # non-ASCII string in the workflow (e.g. "Niterói" in regression.json
    # becomes "NiterÃ³i", which Overpass then can't match).
    with open(workflow_file, "r", encoding="utf-8") as f:
        wf_data = json.load(f)
    for node_json in wf_data["dataflow"]["nodes"]:
        content = node_json.get("content", "")
        # Normalize the raw namespaced type to its legacy uppercase form so
        # PY_CODE_TYPES — keyed on the legacy ids — actually matches. Before
        # this normalization the check silently fell through to False for
        # every node and no workflow content was ever seeded.
        node_type = normalize_type(node_json.get("type", ""))
        if content.strip() and node_type in PY_CODE_TYPES:
            node_json["content"] = seed_node_code(content)
    seeded_tmp = tempfile.NamedTemporaryFile(
        suffix=".json", delete=False, mode="w", encoding="utf-8",
    )
    json.dump(wf_data, seeded_tmp, ensure_ascii=False)
    seeded_tmp.close()

    # DB-stub login + DB-stubbed empty project, then navigate *directly* to
    # /workflow/<project_id> — no signup form, no "+ New Workflow" click on
    # /projects. The stub endpoints need TWO factors: a non-production
    # environment (CURIO_ENV != 'prod') AND CURIO_TESTING; see
    # backend/app/testing/routes.py. A stack booted without the second one
    # answers 404 here, which is why the CI overlays set it explicitly.
    # upload_workflow then imports the seeded JSON onto that canvas.
    # test_project_* tests still exercise the real /auth/signup UI via
    # utils.signup_and_enter_new_workflow.
    username = _workflow_test_username(workflow_file)
    stub_result = stub_login_and_enter_workflow(
        workflow_page,
        frontend_url=workflow_frontend.base_url,
        backend_url=current_server,
        name=f"Workflow Tester ({username})",
        username=username,
        project_name=f"stub_{username}",
    )

    debug_log(
        "fixtures.py:loaded_workflow",
        "About to upload_workflow",
        {
            "workflow_file": workflow_file,
            "nodes_count": spec.nodes_count,
            "page_is_closed": workflow_page.is_closed(),
            "page_url": str(workflow_page.url),
            "stub_username": username,
            "stub_project_id": stub_result["project"]["id"],
        },
        "H3,H4",
    )
    token = stub_result["token"]
    # The class's last workflow is off this page now, and with it goes what stays
    # answered there for its maps, a photo's service (``photo_service``).
    end_routes(workflow_page)
    with stand_ins_in_place(workflow_page, current_server, token, wf_data):
        upload_workflow(
            workflow_page, workflow_frontend, seeded_tmp.name, spec.nodes_count,
        )
        # Once the dataflow is open, as a person caches a collection it reads.
        cache_bucket_collections(current_server, token, declared_bucket_collections(wf_data))
        request.cls.spec = spec
        request.cls.page = workflow_page
        # Whose the dataflow on the page is, and its id, for a call over the API.
        request.cls.token = token
        request.cls.project_id = stub_result["project"]["id"]
        # No node has played on this page. The class keeps what its last page
        # played (``_execute_all_playable_nodes``), and it gets another page for
        # the same workflow in a run that names a whole file between two of its
        # tests, since pytest then collects the folder again.
        request.cls._executed_workflow = None
        # The ground-truth run resolves datasets as this user too, so the files a
        # node derives land where the browser's run puts them.
        request.cls.username = username
        yield
    os.unlink(seeded_tmp.name)
    if env_flags.flag("CURIO_PAUSE_AFTER"):
        input("Tests done — press Enter to close the browser...")
