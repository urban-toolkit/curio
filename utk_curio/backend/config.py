import os
from dotenv import load_dotenv

from utk_curio.common import env_flags, llm_endpoint, run_servers


basedir = os.path.abspath(os.path.dirname(__file__))
load_dotenv(os.path.join(basedir, '.env'))
load_dotenv(os.path.join(basedir, '.flaskenv'))


def _env_flag(name: str, default: bool = False) -> bool:
    """The flag the environment's variable *name* holds, by the rule the
    launcher and the sandbox's reads read ``CURIO_TESTING`` by too
    (``env_flags.flag``)."""
    return env_flags.flag(name, default)


CURIO_ENV = os.environ.get("CURIO_ENV", "dev")  # dev | prod

CURIO_NO_PROJECT = _env_flag("CURIO_NO_PROJECT", False)
# Skipping the projects page implies skipping auth as well: the shared-guest
# auto-signin path is the only way to reach the canvas without a login form.
CURIO_NO_AUTH = _env_flag("CURIO_NO_AUTH", False) or CURIO_NO_PROJECT

ALLOW_GUEST_LOGIN = _env_flag("ALLOW_GUEST_LOGIN", CURIO_ENV != "prod")

# How many reverse proxies in front of the backend add the visitor's address
# to X-Forwarded-For (--proxy-hops). The limits per address read it there
# (ProxyFix, app/__init__.py). With none, each request's own address counts:
# a visitor could write the header themselves.
CURIO_PROXY_HOPS = max(0, int(os.environ.get("CURIO_PROXY_HOPS", "0") or "0"))

GUEST_PROJECT_CLEANUP = _env_flag("GUEST_PROJECT_CLEANUP", False)

CURIO_SHARED_GUEST_USERNAME = os.environ.get(
    "CURIO_SHARED_GUEST_USERNAME", "guest_shared"
)

CURIO_SHARED_GUEST_NAME = os.environ.get(
    "CURIO_SHARED_GUEST_NAME", "Shared Guest"
)

CURIO_PROJECT_EXEC_CACHE = _env_flag("CURIO_PROJECT_EXEC_CACHE", False)

# Catalog author actions (publish/unpublish into <repo_root>/packages/).
# Default ON so dev installs keep working without extra config; operators
# locking down a deployment can disable with =0/false/no/off.
CURIO_ALLOW_FACTORY_CATALOG_PUBLISH = _env_flag(
    "CURIO_ALLOW_FACTORY_CATALOG_PUBLISH", True
)
# Default for catalog parquet + auto-install when the client omits saveOutputDataset.
# OFF by default: saving a node's output to the Data Catalog is opt-in per node,
# so a dataflow does not accumulate a Computed dataset for every node the user
# happens to run. Flip a single node with its Save output toggle, or the whole
# deployment with =1/true/yes/on.
CURIO_DEFAULT_SAVE_NODE_OUTPUT = _env_flag("CURIO_DEFAULT_SAVE_NODE_OUTPUT", False)
# Force re-seeding catalog packages into the guest user's package store at
# startup, even when the per-user seed-state marker would normally skip them.
CURIO_RESEED_PACKAGES = _env_flag("CURIO_RESEED_PACKAGES", False)
# Seed example projects from docs/examples/ on startup.
CURIO_SEED_EXAMPLES = _env_flag("CURIO_SEED_EXAMPLES", False)
# The catalog packages every hosted guest has (--guest-packages), by folder:
# each start adds them to the shared guest's account
# (packages/application/guest_packages.py).
CURIO_GUEST_PACKAGES = tuple(
    name.strip() for name in os.environ.get("CURIO_GUEST_PACKAGES", "").split(",") if name.strip()
)

# Flask debug mode on the backend's dev server. Off by default, and the reason
# is throughput rather than safety: Flask's DefaultJSONProvider pretty-prints
# every jsonify with indent=2 whenever app.debug is true, which measured 1.00s
# against 0.25s to encode and 30.8MB against 19.2MB on a 200k-row frame. /get
# pays that on every artifact fetch, and artifact fetches are 42% of the
# blocked time in the 100-user stress run.
#
# Nothing is lost by it. The interactive debugger debug mode also enables never
# fired anyway: app/__init__.py registers a catch-all errorhandler, so every
# in-request fault is answered there and the response bodies are identical
# either way. Reloading is a separate switch (FLASK_USE_RELOADER in server.py).
#
# The sandbox has always run debug=False; this makes the two processes match.
CURIO_BACKEND_DEBUG = _env_flag("CURIO_BACKEND_DEBUG", False)

# Real-time collaboration, which every backend serves over Socket.IO
# (app/__init__.py): the origins whose pages may open a connection, and its
# namespace, which /api/config/public tells the page.
COLLAB_CORS_ORIGINS = os.environ.get("COLLAB_CORS_ORIGINS", "*")
COLLAB_NAMESPACE = os.environ.get("COLLAB_NAMESPACE", "/collab")

# The address the browser reaches this backend at (--backend-url).
BACKEND_URL = os.environ.get("BACKEND_URL", "")

# This Curio's own LLM endpoints, the single source of truth for what answers a
# user (or guest) who has not configured their own, so the app has no second
# built-in default hiding elsewhere.
#
# They ship EMPTY on purpose: an instance that configures nothing resolves no
# provider, and the agent surfaces say so and link to API Settings. Shipping a
# live third-party endpoint as the built-in default would send an unconfigured
# instance's prompts somewhere its operator never chose.
#
# They come only from the endpoint file the launcher names (--llm-endpoint-file,
# utk_curio/common/llm_endpoint.py), so no URL or key is ever in a process's
# environment or command line. The first endpoint's first model is the
# Deployment default, and the one guests answer with. A variable that used to
# set any of this, left in .env, is not read (app/upgrade_notices.py says so).


def _deployment_endpoints() -> tuple:
    path = os.environ.get(llm_endpoint.ENDPOINT_FILE_VARIABLE, "")
    return llm_endpoint.read_endpoint_file(path) if path else ()


DEFAULT_LLM_ENDPOINTS = _deployment_endpoints()


def _run_servers() -> dict:
    path = os.environ.get(run_servers.SERVERS_FILE_VARIABLE, "")
    return run_servers.read_servers_file(path) if path else {}


# The servers this Curio may ask for runs of a model that take hours, each by
# its name, from the file the launcher names (--run-servers-file,
# utk_curio/common/run_servers.py). With no file there is none, and no address a
# person types is looked up or called.
RUN_SERVERS = _run_servers()


def _is_dev() -> bool:
    """True when the backend is NOT running in production.

    With :func:`_is_testing`, one of the two factors of the test-only routes
    (/api/testing/*, /internal/testing/*) and of a recorded Discovery corpus;
    alone, the gate of the shared guest's package seed at startup.
    """
    return CURIO_ENV != "prod"


def _is_testing() -> bool:
    """True when the backend is running against the dedicated test database.

    A single env flag switches every DB path to a test-only location so dev
    state is never touched by pytest / Playwright. It is read by the rule
    the launcher and the sandbox's reads read it by (``env_flags.testing``).
    """
    return env_flags.testing()


def _test_launch_dir() -> str:
    return os.environ.get("CURIO_LAUNCH_CWD") or os.getcwd()


def _resolve_database_uri() -> str:
    """Return the SQLAlchemy URL to use.

    When ``CURIO_TESTING=1`` the URL points to a dedicated test DB under
    ``<CURIO_LAUNCH_CWD>/.curio/test/urban_workflow_test.db`` (overridable
    via ``DATABASE_URL_TEST``). Otherwise the normal ``DATABASE_URL`` /
    dev default applies.
    """
    if _is_testing():
        explicit = os.environ.get("DATABASE_URL_TEST")
        if explicit:
            return explicit
        state_dir = (os.environ.get("CURIO_STATE_DIR")
                     or os.path.join(_test_launch_dir(), ".curio"))
        test_dir = os.path.join(state_dir, "test")
        os.makedirs(test_dir, exist_ok=True)
        return "sqlite:///" + os.path.join(test_dir, "urban_workflow_test.db")
    return os.environ.get("DATABASE_URL") or "sqlite:///urban_workflow.db"


class Config:
    LOG_TO_STDOUT = os.environ.get('LOG_TO_STDOUT')

    SECRET_KEY = os.environ.get('SECRET_KEY') or 'you-will-never-guess'

    SQLALCHEMY_DATABASE_URI = _resolve_database_uri()
    SQLALCHEMY_TRACK_MODIFICATIONS = True

    # A connection per concurrent request, not SQLAlchemy's default 5 (+10
    # overflow). A request holds its connection for its whole lifetime, and a
    # node run spends most of that waiting on the sandbox -- tens of seconds
    # for an Autark data load -- so the pool is sized by how many people are
    # mid-run, not by how much SQL is being executed. At 50 simultaneous users
    # the default pool ran out and unrelated requests 500ed with "QueuePool
    # limit of size 5 overflow 10 reached" (found by the stress tiers).
    #
    # These are file handles on a local SQLite database, so a large pool costs
    # little; WAL and busy_timeout (see extensions.py) are what actually
    # serialize the writes.
    SQLALCHEMY_ENGINE_OPTIONS = {
        "pool_size": int(os.environ.get("CURIO_DB_POOL_SIZE", "64")),
        "max_overflow": int(os.environ.get("CURIO_DB_POOL_OVERFLOW", "128")),
        "pool_timeout": int(os.environ.get("CURIO_DB_POOL_TIMEOUT", "30")),
        "pool_pre_ping": True,
    }

    WTF_CSRF_ENABLED = True

    ADMINS = ['your-email@example.com']

    SANDBOX_RELATIVE_PATH = (os.environ.get('SANDBOX_RELATIVE_PATH') or
                             '../sandbox')
    FRONTEND_RELATIVE_PATH = (os.environ.get('FRONTEND_RELATIVE_PATH') or
                                '../urban-workflows')
    FRONTEND_PORT = os.environ.get('FRONTEND_PORT') or 8080
    SANDBOX_PORT = os.environ.get('SANDBOX_PORT') or 2000
    BACKEND_PORT = os.environ.get('BACKEND_PORT') or 5002
