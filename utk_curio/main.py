#!/usr/bin/env python3
"""curio.py's entry point: the argument parser and the start sequence.

The pieces it calls live in utk_curio/cli/.
"""

import argparse
import os
import signal
import sys
import threading

from utk_curio.cli import backend_group, dataflow, examples, lifecycle, logs
from utk_curio.cli.arguments import backend_url_arg, base_path_arg, get_command_prefix
from utk_curio.cli.dependencies import (
    _skip_dep_install,
    install_framework_requirements,
    install_manifest_dependencies,
    require_supported_python,
    seed_duckdb_extensions,
)
from utk_curio.cli.environment import set_environment_variables
from utk_curio.cli.example_downloads import start_example_downloads
from utk_curio.cli.frontend_build import (
    NO_SOURCE_TO_BUILD,
    _frontend_has_source,
    _frontend_must_build,
    _require_supported_node,
)
from utk_curio.cli.lifecycle import clean_shutdown, signal_handler
from utk_curio.cli.logs import COLOR_BACKEND, COLOR_FRONTEND, log_always, log_info, print_output_queue, setup_logging
from utk_curio.cli.services import start_backend, start_frontend, start_sandbox
from utk_curio.cli.test_runner import run_tests
from utk_curio.common.open_files import raise_limit as raise_open_files_limit


def _kept(name, process):
    """``(name, process)``, the server *name* kept among those the launcher
    stops, as its wait watches it. *name* is its output's name in the log."""
    lifecycle.processes.append(process)
    return name, process


def _start_backends(args) -> list:
    """One backend on the backend's host and port, or with
    --backend-processes above 1, several behind nginx there
    (``cli/backend_group.py``), which watch themselves. The servers the
    launcher's wait watches: the one backend, or none."""
    if args.backend_processes > 1:
        backend_group.start_backend_group(args.backend_host, args.backend_port, args.backend_processes)
        return []
    return [_kept("Backend", start_backend(args.backend_host, args.backend_port))]


def main():
    # Before the launcher's signal handlers: Ctrl+C is the command's own.
    for name, command in (("dataflow", dataflow), ("examples", examples)):
        if sys.argv[1:2] == [name]:
            sys.exit(command.main(sys.argv[2:], get_command_prefix()))

    # Local, like every backend and sandbox import in the launcher: it must
    # stay importable without the sandbox stack. Needed here so --help can
    # quote the floor rather than restate it.
    from utk_curio.sandbox.isolation import supervisor

    # Capture Docker shutdown (SIGINT and SIGTERM)
    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)

    command_prefix = get_command_prefix()

    # 'test' has its own flag set; keep it out of the start/setup parser.
    if len(sys.argv) > 1 and sys.argv[1] == "test":
        run_tests(sys.argv[2:], command_prefix)

    parser = argparse.ArgumentParser(
        description="Curio's multi-server management tool.",
        formatter_class=argparse.RawTextHelpFormatter,
        epilog=f"""
    Examples:
        {command_prefix} start                       # Start all servers (backend, sandbox, frontend)
        {command_prefix} start backend               # Start only the backend (localhost:5002)
        {command_prefix} start sandbox               # Start only the sandbox (localhost:2000)
        {command_prefix} test                        # Run the test suite ('test --help' for suites)
        {command_prefix} dataflow                    # Build and run dataflows ('dataflow --help' for commands)
        {command_prefix} examples                    # Run the dataflows Curio ships ('examples --help' for commands)
        {command_prefix} --verbose                   # Verbosity level (e.g., 0=silent, 1=normal, 2=debug)
        {command_prefix} --force-rebuild             # Rebuild the frontend, then exit
        {command_prefix} --force-db-init             # Apply the backend database's pending migrations, then exit
    """
    )
    
    parser.add_argument(
        "command",
        nargs="?",
        choices=["start", "setup", "test", "dataflow", "examples"],
        help=(
            "Command to execute "
            "(start: launch the servers, automatically running setup first; "
            "setup: install framework + manifest python deps for this "
            "interpreter and exit, no servers; "
            "test: run the test suite, see 'test --help'; "
            "dataflow: build and run dataflows, see 'dataflow --help'; "
            "examples: run the dataflows Curio ships, see 'examples --help')"
        ),
    )
    parser.add_argument(
        "server", nargs="?", default="all", choices=["all", "frontend", "backend", "sandbox"],
        help="Script to manage Curio's servers (all, frontend, backend, sandbox)"
    )
    parser.add_argument(
        "--backend-host", default="127.0.0.1", help="Host for the backend server (default: 127.0.0.1)"
    )
    parser.add_argument(
        "--backend-port", default="5002", help="Port for the backend server (default: 5002)"
    )
    parser.add_argument(
        "--sandbox-host", default="127.0.0.1", help="Host for the sandbox server (default: 127.0.0.1)"
    )
    parser.add_argument(
        "--sandbox-port", default="2000", help="Port for the sandbox server (default: 2000)"
    )
    parser.add_argument(
        "--frontend-host", default="localhost", help="Host for the frontend server (default: localhost)"
    )
    parser.add_argument(
        "--frontend-port", default="8080", help="Port for the frontend server (default: 8080)"
    )
    parser.add_argument(
        "--base-path", type=base_path_arg, default="", metavar="PATH",
        help=(
            "URL path the web app is served under, such as /app behind a "
            "reverse proxy (default: the root of the host). Not with --dev."
        ),
    )
    parser.add_argument(
        "--backend-url", type=backend_url_arg, default=None, metavar="URL",
        help=(
            "Address the browser reaches the backend at, such as "
            "https://example.org/app/api behind a reverse proxy (default: "
            "http://<backend-host>:<backend-port>)."
        ),
    )
    parser.add_argument(
        "--verbose", type=int, default=1, help="Verbosity level (e.g., 0=silent, 1=normal, 2=debug)"
    )
    parser.add_argument(
        "--log-to-stdout", action=argparse.BooleanOptionalAction, default=None,
        help=(
            "Whether the backend and sandbox write their logs to their output, "
            "which the launcher keeps in its own log, rather than to "
            "utk_curio/logs/ (sets LOG_TO_STDOUT). Default: on."
        ),
    )
    parser.add_argument(
        "--no-project", action="store_true", default=False,
        help=(
            "Skip login and projects pages "
            "(sets CURIO_NO_AUTH=1, CURIO_NO_PROJECT=1). "
            "Default: off (CURIO_NO_PROJECT=0)"
        )
    )
    parser.add_argument(
        "--deploy", action="store_true", default=False,
        help=(
            "Run as a multi-user instance: enable authentication and projects "
            "(sets CURIO_NO_AUTH=0, CURIO_NO_PROJECT=0). This is the only way "
            "to turn auth on, so use it locally too when you need the login "
            "page. Also isolates node execution where the host supports it."
        ),
    )
    parser.add_argument(
        "--shared-guest-name", default=None, metavar="NAME",
        help=(
            "Display name of the shared guest, the one account every guest "
            "sign-in uses (sets CURIO_SHARED_GUEST_NAME, default 'Shared Guest')."
        ),
    )
    parser.add_argument(
        "--shared-guest-username", default=None, metavar="NAME",
        help=(
            "Username of the shared guest (sets CURIO_SHARED_GUEST_USERNAME, "
            "default guest_shared). No registered account may use it."
        ),
    )
    parser.add_argument(
        "--guest-packages", default=None, metavar="PACKAGES",
        help=(
            "Comma-separated catalog packages, each by its folder name "
            "(<id>@<major>), that every guest has: each start adds them, with "
            "the packages they need, to the shared guest's account, installs "
            "their libraries with the examples', and takes off what an earlier "
            "start added that the list no longer names (sets "
            "CURIO_GUEST_PACKAGES). A name that is not a package of the "
            "catalog stops the start."
        ),
    )
    parser.add_argument(
        "--testing", action="store_true",
        help=(
            "Run against the dedicated test database under .curio/test/ and "
            "mount the test-only /api/testing routes (sets CURIO_TESTING=1). "
            "Also the one exemption to --deploy requiring isolated execution: "
            "a rig that creates its own accounts on one machine may run them "
            "unisolated. Not for a real instance: the testing routes reset the "
            "database and sign in as any user without a password."
        ),
    )
    parser.add_argument(
        "--with-examples", action="store_true", default=False,
        help=(
            "Give Curio's own account the dataflows of docs/examples/ on startup, "
            "which everyone opens and copies (sets "
            "CURIO_SEED_EXAMPLES=1), and download what they need that is not on this "
            "machine, their models' weights included, several GB, while Curio runs."
        ),
    )
    parser.add_argument(
        "--reseed", action="store_true", default=False,
        help=(
            "Force re-seeding of catalog packages into the guest user's package "
            "store on startup (sets CURIO_RESEED_PACKAGES=1)"
        ),
    )
    parser.add_argument(
        "--allow-publish", action=argparse.BooleanOptionalAction, default=True,
        help=(
            "Allow Publish/Unpublish in the node, data and agent catalogs (sets "
            "CURIO_ALLOW_FACTORY_CATALOG_PUBLISH=1). "
            "Pass --no-allow-publish to lock these author actions down."
        ),
    )
    parser.add_argument(
        "--exec-memory-mb", type=int, default=None,
        help=(
            "Memory an isolated node's processes may use together, in MB: a "
            "cgroup limit, or where the container cannot give each node a "
            "cgroup, what it may allocate on top of the interpreter its child "
            "starts with (sets CURIO_EXEC_MEMORY_MB, default "
            f"4096, floor {supervisor.MIN_EXEC_MEMORY_MB}). Note the real host "
            "ceiling is this times --exec-parallelism."
        ),
    )
    parser.add_argument(
        "--exec-timeout", type=int, default=None,
        help=(
            "Wall-clock allowance per isolated node, in seconds (sets "
            "CURIO_EXEC_TIMEOUT, default 300); its CPU time may reach this "
            "times the CPUs the sandbox can use. Keep it below the backend's "
            "600s deadline so a slow node reports a clear message."
        ),
    )
    parser.add_argument(
        "--exec-parallelism", type=int, default=None,
        help=(
            "How many isolated nodes may run at once (sets "
            "CURIO_EXEC_PARALLELISM). Defaults to half the host's cores, "
            "capped at 8, with a floor of 2: the ceiling is memory, roughly "
            "this times --exec-memory-mb."
        ),
    )
    parser.add_argument(
        "--js-parallelism", type=int, default=None, metavar="N",
        help=(
            "How many JavaScript nodes the sandbox runs at once (sets "
            "CURIO_JS_PARALLELISM). Defaults to half the host's cores, from 2 "
            "to 16."
        ),
    )
    parser.add_argument(
        "--read-parallelism", type=int, default=None, metavar="N",
        help=(
            "How many reads the sandbox makes at once, each in a process of "
            "its own: stored rasters, geo tables, lists and dicts, previews, "
            "a dataset's extent, a Parquet dataset's first rows, exports, "
            "imports, a Discovery job's files and areas, thumbnails and "
            "the details of a collection's files (sets "
            "CURIO_READ_PARALLELISM). Defaults to the CPUs the sandbox can "
            "use, from 2 to 8."
        ),
    )
    parser.add_argument(
        "--package-workers", type=int, default=None, metavar="N",
        help=(
            "How many package backend handlers run at once (sets "
            "CURIO_PACKAGE_WORKERS). Defaults to half the host's cores, from 2 "
            "to 8."
        ),
    )
    parser.add_argument(
        "--backend-processes", type=int, default=1, metavar="N",
        help=(
            "How many backend processes serve, each keeping the dataflows it "
            "owns (default 1). Above 1 they serve behind nginx on the "
            "backend's host and port, which sends each request to the process "
            "that owns its dataflow; nginx must be on PATH. Not with --dev."
        ),
    )
    parser.add_argument(
        "--js-registry-url", default=None, metavar="URL",
        help=(
            "The npm registry a package build fetches JavaScript dependencies "
            "from (sets CURIO_JS_REGISTRY_URL): every request, and every "
            "redirect the registry answers with, stays at this URL or under "
            "it. No default: without it, a build that needs a JavaScript "
            "dependency is refused."
        ),
    )
    parser.add_argument(
        "--js-block-unpinned", action=argparse.BooleanOptionalAction, default=None,
        help=(
            "Whether a package build refuses a JavaScript dependency without a "
            "pinned version, rather than warning (sets CURIO_JS_BLOCK_UNPINNED). "
            "Default: off."
        ),
    )
    parser.add_argument(
        "--db-pool-size", type=int, default=None, metavar="N",
        help=(
            "Database connections the backend keeps open (sets "
            "CURIO_DB_POOL_SIZE, default 64)."
        ),
    )
    parser.add_argument(
        "--db-pool-overflow", type=int, default=None, metavar="N",
        help=(
            "Connections the backend may open beyond --db-pool-size while all "
            "of those are in use (sets CURIO_DB_POOL_OVERFLOW, default 128)."
        ),
    )
    parser.add_argument(
        "--db-pool-timeout", type=int, default=None, metavar="SECONDS",
        help=(
            "How long a request waits for a free database connection before it "
            "fails (sets CURIO_DB_POOL_TIMEOUT, default 30)."
        ),
    )
    parser.add_argument(
        "--proxy-hops", type=int, default=None, metavar="N",
        help=(
            "How many reverse proxies in front of the backend add the visitor's "
            "address to X-Forwarded-For; the limits per address (sign-in "
            "attempts, error reports, a dashboard's runs, map tiles) then read "
            "it there (sets CURIO_PROXY_HOPS, default 0: each request's own "
            "address). Give no more than the proxies that add it."
        ),
    )
    parser.add_argument(
        "--catalog-root", default=None, metavar="PATH",
        help=(
            "Directory for the shared Data Catalog (hub read + publish "
            "target; sets CURIO_CATALOG_ROOT). Defaults to "
            "<repo_root>/datasets/. Point it at a writable, persistent path "
            "for pip/Docker deployments."
        ),
    )
    parser.add_argument(
        "--discovery-max-download-mb", type=int, default=None, metavar="MB",
        help=(
            "The largest file the Discovery Catalog downloads or adds from a bucket, "
            "in megabytes (sets CURIO_DISCOVERY_MAX_DOWNLOAD_MB, default 1024). A "
            "source's manifest may set a lower limit for itself."
        ),
    )
    parser.add_argument(
        "--discovery-root", default=None, metavar="PATH",
        help=(
            "Directory the shipped Discovery Catalog sources are read from "
            "(sets CURIO_DISCOVERY_ROOT). Defaults to <repo_root>/discovery/. "
            "An operator's own sources stay under .curio/discovery/."
        ),
    )
    parser.add_argument(
        "--media-cache-max-gb", type=float, default=None, metavar="GB",
        help=(
            "How much each account may hold in cached bucket files and "
            "downloaded street-level images, in gigabytes (sets "
            "CURIO_MEDIA_CACHE_MAX_GB, default 20)."
        ),
    )
    parser.add_argument(
        "--media-cache-max-file-gb", type=float, default=None, metavar="GB",
        help=(
            "The largest file Cache files copies from a bucket, in gigabytes "
            "(sets CURIO_MEDIA_CACHE_MAX_FILE_GB, default 4). A collection "
            "holding a larger file is refused before any file is copied."
        ),
    )
    parser.add_argument(
        "--map-tiles-max-gb", type=float, default=None, metavar="GB",
        help=(
            "How much disk the map tiles of large rasters and of collections' "
            "raster files may take together, in gigabytes (sets "
            "CURIO_MAP_TILES_MAX_GB, default 10). Past it, those of the "
            "rasters shown longest ago go first, and are made again when a "
            "map asks for them."
        ),
    )
    parser.add_argument(
        "--packages-root", default=None, metavar="PATH",
        help=(
            "Directory the shared Node Catalog is read from and published to "
            "(sets CURIO_PACKAGES_ROOT). Defaults to <repo_root>/packages/. "
            "Start it from a copy of that directory: the built-in nodes are "
            "installed from it."
        ),
    )
    parser.add_argument(
        "--model-weights-dir", default=None, metavar="PATH",
        help=(
            "Directory the weights of model packages that fetch them download "
            "into, on first use or at a start with --with-examples, and are read "
            "from in place: "
            "<PATH>/<package id>@<major>/<revision>/, as scripts/fetch_model_weights.py "
            "--into PATH writes them too (sets CURIO_MODEL_WEIGHTS_DIR). "
            "Defaults to ~/.curio/model-weights, one folder for all your clones "
            "and installs, and, where nodes run isolated, as with --deploy, to "
            "each package's own folder. The server writes it, and every "
            "account must be able to read it: isolated nodes read it."
        ),
    )
    parser.add_argument(
        "--monitor-dir", default=None, metavar="PATH",
        help=(
            "Directory the monitor page keeps its histories in, the last 90 "
            "days, one file each, which every backend process writes and a "
            "restart keeps (sets CURIO_MONITOR_DIR). Default: .curio/monitor. "
            "Name a folder outside .curio when a deploy deletes .curio. The "
            "backend keeps it readable by its own account alone."
        ),
    )
    parser.add_argument(
        "--bucket-mounts-dir", default=None, metavar="PATH",
        help=(
            "Directory where the bucket mount service's mounts appear in this "
            "container, /bucket-mounts with docker-compose.bucket-mounts.yml "
            "(sets CURIO_BUCKET_MOUNTS_DIR). Give --bucket-mount-socket with it."
        ),
    )
    parser.add_argument(
        "--bucket-mount-socket", default=None, metavar="PATH",
        help=(
            "The bucket mount service's control socket, "
            "/run/curio-bucket-mounts/rc.sock with docker-compose.bucket-mounts.yml "
            "(sets CURIO_BUCKET_MOUNT_SOCKET). Give --bucket-mounts-dir with it. "
            "Under --deploy, its folder is made readable by its owner alone."
        ),
    )
    parser.add_argument(
        "--save-node-outputs", action=argparse.BooleanOptionalAction, default=None,
        help=(
            "Whether a new node's 'Save output' toggle starts on (sets "
            "CURIO_DEFAULT_SAVE_NODE_OUTPUT). Default: off. Users can still "
            "flip it on each node."
        ),
    )
    # This Curio's own LLM endpoint: one file, read by the backend alone, so
    # neither its URL nor its key is ever on a command line (which every user
    # on the host can read), in the environment node code inherits, or in the
    # browser. It is the only LLM setting there is.
    parser.add_argument(
        "--llm-endpoint-file", default=None, metavar="PATH",
        help=(
            "File of this Curio's own LLM endpoints, one [section] each with its "
            "api_key, its models and, optionally, its base_url and provider (see "
            "DEPLOYMENT.md, LLM configurations). The first section's first model "
            "is Curio's default and the guests'; signed-in users can pick any of "
            "the file's models in API Settings. Only the backend reads it. "
            "Without it, Curio offers no models of its own and users add "
            "theirs in API Settings. Under --deploy, the execution user must not "
            "be able to read it."
        ),
    )
    # The same for the servers this Curio asks for runs: their keys are in one
    # file that the backend alone reads.
    parser.add_argument(
        "--run-servers-file", default=None, metavar="PATH",
        help=(
            "File of the servers this Curio may ask for runs of a model that take "
            "hours, one [section] each, named by the server's address, with its "
            "key, its certificate and, optionally, its port (see DEPLOYMENT.md, "
            "Servers for long runs). Only the backend reads it. Without it, Curio "
            "asks no server. Under --deploy, the execution user must not be able "
            "to read it."
        ),
    )
    parser.add_argument(
        "--agent-search-url", default=None, metavar="TEMPLATE",
        help=(
            "URL template for the agents' web-search tool, with {q} for the "
            "query (sets CURIO_SEARCH_URL). Defaults to DuckDuckGo's "
            "keyless Instant Answer API. Point it at a local SearXNG, "
            "SerpAPI, or Google Programmable Search for ranked web results."
        ),
    )
    parser.add_argument(
        "--solve-max-attempts", type=int, default=None, metavar="N",
        help=(
            "How many times Solve may try one node, counting the first "
            "generation (sets CURIO_SOLVE_MAX_ATTEMPTS, default 40)."
        ),
    )
    parser.add_argument(
        "--solve-node-budget", type=int, default=None, metavar="SECONDS",
        help=(
            "Wall-clock budget of Solve's repair of a node solved on its own, in "
            "seconds (sets CURIO_SOLVE_NODE_BUDGET, default 900)."
        ),
    )
    parser.add_argument(
        "--solve-session-deadline", type=int, default=None, metavar="SECONDS",
        help=(
            "How long one Solve session keeps managing the dataflow, in "
            "seconds; a node in the session gets what is left of it as its "
            "budget (sets CURIO_SOLVE_SESSION_DEADLINE, default 900)."
        ),
    )
    parser.add_argument(
        "--solve-batch-deadline", type=int, default=None, metavar="SECONDS",
        help=(
            "Outer bound on a Solve batch, in seconds (sets "
            "CURIO_SOLVE_BATCH_DEADLINE, default 2700)."
        ),
    )
    parser.add_argument(
        "--validation-exec-timeout", type=int, default=None, metavar="SECONDS",
        help=(
            "Per-node timeout of the runs an agent makes to validate code, in "
            "seconds (sets CURIO_VALIDATION_EXEC_TIMEOUT, default 300)."
        ),
    )
    parser.add_argument(
        "--validation-node-limit", type=int, default=None, metavar="N",
        help=(
            "How many nodes one agent validation run may execute; ancestors "
            "that reuse an earlier output do not count (sets "
            "CURIO_VALIDATION_NODE_LIMIT, default 25)."
        ),
    )
    parser.add_argument(
        "--collab-origins", default=None, metavar="ORIGINS",
        help=(
            "Comma-separated origins whose pages may open a Socket.IO connection "
            "to the backend, or * for any (sets COLLAB_CORS_ORIGINS, default *). "
            "Use * only on a trusted network."
        ),
    )
    parser.add_argument(
        "--collab-namespace", default=None, metavar="NAMESPACE",
        help=(
            "The backend's Socket.IO namespace (sets COLLAB_NAMESPACE, default "
            "/collab)."
        ),
    )
    parser.add_argument(
        "--dev", action="store_true", default=False,
        help=(
            "Serve the frontend from the webpack dev server, with hot reload "
            "and a development bundle (sets CURIO_DEV=1). Default: off -- the "
            "built bundle in dist/ is served instead, which loads far faster."
        ),
    )
    parser.add_argument(
        "--force-rebuild", action="store_true",
        help="Force rebuild of the frontend"
    )
    parser.add_argument(
        "--force-db-init", action="store_true",
        help="With no command: apply the backend database's pending migrations, then exit"
    )

    # Display help if no arguments are given
    if len(sys.argv) == 1:
        parser.print_help()
        sys.exit(0)

    args = parser.parse_args()

    # Before anything is set up, installed or started.
    if args.backend_processes < 1:
        parser.error("--backend-processes must be at least 1")
    if args.backend_processes > backend_group.MAX_PROCESSES:
        parser.error(
            f"--backend-processes is at most {backend_group.MAX_PROCESSES}: "
            "a dataflow id's first two hex digits name its process"
        )
    if args.backend_processes > 1 and args.dev:
        parser.error(
            "--backend-processes above 1 runs the backends without Werkzeug's "
            "reloader; --dev runs one backend"
        )
    if args.command == "start" and args.server in ("all", "backend"):
        backend_group.refuse_without_nginx(args.backend_processes)

    # CURIO_DEV stays the mechanism every other launcher already sets -- the
    # Dockerfile pins it to 0, scripts/test.sh and the e2e fixtures to 1 -- so an
    # inherited value still applies when the flag is absent. The flag wins.
    if args.dev:
        os.environ["CURIO_DEV"] = "1"
    else:
        os.environ.setdefault("CURIO_DEV", "0")
    if args.base_path and os.environ["CURIO_DEV"] == "1":
        parser.error("--base-path applies to the built frontend, not to the --dev server")
    # A pip install carries the built page without its source, so a build of
    # the page stops here, before anything starts. A start builds the page only
    # when it serves it, and with no command only --force-rebuild builds it.
    serves_the_page = args.command == "start" and args.server in ("all", "frontend")
    rebuilds_the_page = not args.command and args.force_rebuild
    if (
        (serves_the_page or rebuilds_the_page)
        and not _frontend_has_source()
        and _frontend_must_build(args.force_rebuild)
    ):
        parser.error(NO_SOURCE_TO_BUILD)

    setup_logging(args.server)
    logs.verbosity = int(args.verbose)
    # Before anything is installed or started, on setup, start and the
    # --force-* steps alike.
    require_supported_python()

    set_environment_variables(
        backend_host=args.backend_host,
        backend_port=args.backend_port,
        sandbox_host=args.sandbox_host,
        sandbox_port=args.sandbox_port,
        no_project=args.no_project,
        deploy=args.deploy,
        with_examples=args.with_examples,
        reseed=args.reseed,
        allow_publish=args.allow_publish,
        testing=args.testing,
        catalog_root=args.catalog_root,
        exec_memory_mb=args.exec_memory_mb,
        exec_timeout=args.exec_timeout,
        exec_parallelism=args.exec_parallelism,
        agent_search_url=args.agent_search_url,
        backend_url=args.backend_url,
        discovery_root=args.discovery_root,
        packages_root=args.packages_root,
        model_weights_dir=args.model_weights_dir,
        monitor_dir=args.monitor_dir,
        bucket_mounts_dir=args.bucket_mounts_dir,
        bucket_mount_socket=args.bucket_mount_socket,
        save_node_outputs=args.save_node_outputs,
        solve_max_attempts=args.solve_max_attempts,
        solve_node_budget=args.solve_node_budget,
        solve_session_deadline=args.solve_session_deadline,
        solve_batch_deadline=args.solve_batch_deadline,
        validation_exec_timeout=args.validation_exec_timeout,
        validation_node_limit=args.validation_node_limit,
        discovery_max_download_mb=args.discovery_max_download_mb,
        media_cache_max_gb=args.media_cache_max_gb,
        media_cache_max_file_gb=args.media_cache_max_file_gb,
        map_tiles_max_gb=args.map_tiles_max_gb,
        db_pool_size=args.db_pool_size,
        db_pool_overflow=args.db_pool_overflow,
        db_pool_timeout=args.db_pool_timeout,
        proxy_hops=args.proxy_hops,
        package_workers=args.package_workers,
        js_parallelism=args.js_parallelism,
        read_parallelism=args.read_parallelism,
        js_registry_url=args.js_registry_url,
        js_block_unpinned=args.js_block_unpinned,
        shared_guest_name=args.shared_guest_name,
        shared_guest_username=args.shared_guest_username,
        guest_packages=args.guest_packages,
        collab_origins=args.collab_origins,
        collab_namespace=args.collab_namespace,
        log_to_stdout=args.log_to_stdout,
        llm_endpoint_file=args.llm_endpoint_file,
        run_servers_file=args.run_servers_file,
    )

    # Handle standalone rebuild or db init without starting servers. Neither
    # depends on --dev: --force-rebuild rebuilds the dist/ the default mode
    # serves, so it matters most when --dev is off.
    if not args.command:
        if args.force_rebuild:
            log_info("Rebuilding frontend...", COLOR_FRONTEND, 0)
            start_frontend(args.frontend_host, int(args.frontend_port), force_rebuild=True, no_server=True)
        if args.force_db_init:
            log_info("Applying the backend database's pending migrations...", COLOR_BACKEND, 0)
            start_backend(args.backend_host, args.backend_port, no_server=True)
        sys.exit(0)

    if args.command == "setup":
        install_framework_requirements()
        # Blocking: this command exits on the next line, and reporting a broken
        # install is most of the value of running setup on its own.
        install_manifest_dependencies(block_on_verify=True)
        sys.exit(0)

    if args.command == "start":
        _require_supported_node()
        # Every server inherits this process's limit on open files.
        raise_open_files_limit()
        if args.server == "all":
            log_always("Starting all servers (backend, sandbox, frontend)...")
        # A deployment's frontend with nothing to build needs none of the checks
        # below, so it starts first: after a deploy the page is back within
        # seconds of the container starting, and its banner explains the wait
        # for the backend. A local start keeps the old order, so its page does
        # not open on a backend that is still starting, and a build waits until
        # the backend and sandbox are up, as it always has.
        frontend_first = (
            args.server == "all" and args.deploy and not _frontend_must_build(args.force_rebuild)
        )
        # The servers this start runs itself, which its wait watches; the
        # backend group watches its own.
        servers = []
        if frontend_first:
            servers.append(_kept("Frontend", start_frontend(args.frontend_host, int(args.frontend_port), force_rebuild=args.force_rebuild, base_path=args.base_path)))
        try:
            # Mirror the ``shutil.which("npm")`` check at the top of
            # ``start_frontend``: catch drifted Python envs at launch instead
            # of crashing the sandbox/backend on its first module-level import.
            # Framework first (gives us Flask + manifest-parsing deps), then
            # the manifest walk (covers builtin's data-ops libs + every other
            # installed package's declared python deps).
            if args.server in ("all", "backend", "sandbox") and not _skip_dep_install():
                install_framework_requirements()
                install_manifest_dependencies()

            # autk-db runs in Node in the sandbox (Autark's data path) and in the
            # backend (the Discovery Catalog's OpenStreetMap downloads), and
            # installs DuckDB's spatial extension. Seed it from the copy Curio
            # ships so that never becomes a download (#318).
            if args.server in ("all", "backend", "sandbox"):
                seed_duckdb_extensions()
        except SystemExit:
            # A failed check ends the start with its own exit code, and the
            # frontend started above must not outlive it.
            for process in lifecycle.processes:
                process.terminate()
            raise

        if args.server == "all":
            servers += _start_backends(args)
            servers.append(_kept("Sandbox", start_sandbox(args.sandbox_host, args.sandbox_port)))
            if not frontend_first:
                servers.append(_kept("Frontend", start_frontend(args.frontend_host, int(args.frontend_port), force_rebuild=args.force_rebuild, base_path=args.base_path)))
        else:
            if args.server == "backend":
                servers += _start_backends(args)
            elif args.server == "sandbox":
                servers.append(_kept("Sandbox", start_sandbox(args.sandbox_host, args.sandbox_port)))
            elif args.server == "frontend":
                servers.append(_kept("Frontend", start_frontend(args.frontend_host, int(args.frontend_port), force_rebuild=args.force_rebuild, base_path=args.base_path)))

        # Beside the servers, which wait for none of it.
        if args.server in ("all", "backend"):
            answering = [(args.backend_host, args.backend_port)]
            if args.server == "all":
                answering.append((args.sandbox_host, args.sandbox_port))
            start_example_downloads(answering)

        # Monitor the threads
        logging_thread = threading.Thread(target=print_output_queue, daemon=True)
        logging_thread.start()

        try:
            # Until the launcher stops. A server that exits by itself stops
            # every server, with an error, as one of the backend group does.
            lifecycle.watch(servers)
            # Stopped on the backend group's thread: not before that thread
            # stopped every server.
            lifecycle.wait_for_the_stop()
        except KeyboardInterrupt:
            clean_shutdown()
        # With an error when a server exited by itself.
        sys.exit(lifecycle.exit_status)
    else:
        parser.print_help()

if __name__ == "__main__":
    main()
