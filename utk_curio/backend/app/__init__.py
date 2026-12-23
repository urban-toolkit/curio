from flask import Flask, request, make_response, jsonify
from werkzeug.exceptions import HTTPException
import os
import logging
import traceback
from logging.handlers import RotatingFileHandler

from utk_curio.backend.config import Config as config_class
from utk_curio.backend.config import _is_dev, _is_testing
from utk_curio.backend.extensions import db, migrate, not_written_now
from utk_curio.common import backend_processes, shared_constants

#: The header a dashboard viewer's tab sends its run's token in.
RUN_TOKEN_HEADER = shared_constants.read("dashboardRuns")["runTokenHeader"]
#: The header every request of a dataflow's page names that dataflow in, by
#: which a start of several backend processes routes it (``cli/backend_group.py``).
DATAFLOW_HEADER = backend_processes.ROUTE_HEADER


CORS_HEADERS = {
    "Access-Control-Allow-Origin": "*",
    # Allow-Headers is what a browser may SEND, and is not the same list as
    # Expose-Headers below, which is what it may READ. X-Curio-Accept-Geometry
    # is a custom request header, so sending it makes the request non-simple
    # and the browser preflights it; a preflight this list does not cover is
    # rejected, the fetch throws, and the canvas falls back to JSON. That
    # failure is invisible from the outside -- the data still arrives -- which
    # is exactly how it shipped green until an e2e test watched the wire.
    # RUN_TOKEN_HEADER is what a dashboard viewer's tab follows its run with,
    # and DATAFLOW_HEADER what every request of a dataflow's page names it in.
    "Access-Control-Allow-Headers": ",".join((
        "Content-Type",
        "Authorization",
        "X-Curio-Accept-Geometry",
        RUN_TOKEN_HEADER,
        DATAFLOW_HEADER,
    )),
    "Access-Control-Allow-Methods": "GET,PUT,POST,PATCH,DELETE,OPTIONS",
    # Expose Content-Disposition so cross-origin clients (e.g. dataset export)
    # can read the friendly download filename returned by send_file.
    #
    # The X-Curio-* set is what the Arrow artifact path sends instead of the
    # JSON body's inline fields: kind, dtypes, row counts, which columns are
    # JSON-encoded, which are index levels. The canvas runs on a different
    # origin from the backend, so a header missing from this list is
    # unreadable rather than merely unnoticed, and the payload would decode
    # into an envelope with no dataType. ARROW_RESPONSE_HEADERS in the
    # sandbox route is the source of truth; a test pins that this covers it.
    # X-Curio-Raster is the raster route's description of the GeoTIFF it
    # sends (RASTER_META_HEADER in sandbox/util/rasters.py), pinned the same
    # way.
    "Access-Control-Expose-Headers": ",".join((
        "Content-Disposition",
        "X-Curio-Kind",
        "X-Curio-Filename",
        "X-Curio-Rows",
        "X-Curio-Schema",
        "X-Curio-Preview",
        "X-Curio-Preview-Rows",
        "X-Curio-Total-Rows",
        "X-Curio-Encoded-Object-Columns",
        "X-Curio-Frame-Metadata",
        "X-Curio-Crs",
        "X-Curio-Index-Columns",
        "X-Curio-Resettable-Index-Columns",
        "X-Curio-Raster",
    )),
    "Access-Control-Max-Age": "600",
}


def _apply_cors(response):
    for k, v in CORS_HEADERS.items():
        response.headers[k] = v
    return response


def create_app(config_class=config_class, *, startup_work=None):
    """The backend's Flask app.

    *startup_work* says whether this process does the startup work held here:
    the dev packages seeded, the guest cleanup, the kept outputs' sweep and
    the runs' folders saved outputs record opened to invited editors once.
    None, the default, means it does when it is the home process
    (``common/backend_processes.py``). ``server.py`` says, since under
    Werkzeug's reloader only the process that serves does it, and the
    migration before a start says no.
    """
    from utk_curio.common import backend_processes

    if startup_work is None:
        startup_work = backend_processes.is_home()

    # Flask app
    app = Flask(__name__)
    app.config.from_object(config_class)

    # With isolation on, this process reads no raster or bundle itself: the
    # sandbox reads each in a process of its own (reads.py), and a read
    # made here fails instead (sandbox/reads/geo_open.py).
    from utk_curio.backend.app.discovery.infrastructure import media_dirs
    from utk_curio.sandbox.reads import geo_open
    geo_open.mark_server("backend", media_dirs.isolation_on)

    # Behind the site's proxies (--proxy-hops), each of which adds the address
    # it was reached from to X-Forwarded-For, every limit per address (sign-in
    # attempts, the monitor's error reports, a dashboard's runs) reads the
    # visitor's as request.remote_addr: the one the outermost of those proxies
    # added. With no proxy named the header is not read, since anyone reaching
    # the backend directly could write it.
    from utk_curio.backend import config as _config
    if _config.CURIO_PROXY_HOPS > 0:
        from werkzeug.middleware.proxy_fix import ProxyFix
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=_config.CURIO_PROXY_HOPS)

    db.init_app(app)
    migrate.init_app(app, db)

    # Each request's time, for the monitor's Usage tab: before any other hook,
    # so its stamp comes first and its count last (monitor/requests.py).
    from utk_curio.backend.app.monitor import requests as monitor_requests
    monitor_requests.install(app)

    # Settings whose meaning changed in this release. Warns and continues:
    # each of these leaves a working boot and a quietly broken feature.
    from utk_curio.backend.app.upgrade_notices import check_upgrade_notices
    check_upgrade_notices()

    from utk_curio.backend.app.api import bp as api_bp
    app.register_blueprint(api_bp, url_prefix='')

    from utk_curio.backend.app.users import bp as users_bp
    app.register_blueprint(users_bp)

    from utk_curio.backend.app.users.routes import auth_bp, config_bp
    app.register_blueprint(auth_bp)
    app.register_blueprint(config_bp)

    from utk_curio.backend.app.users.connection_keys_routes import connection_keys_bp
    app.register_blueprint(connection_keys_bp)

    from utk_curio.backend.app.projects.routes import projects_bp
    app.register_blueprint(projects_bp)
    # What a dataflow's invited editors ask its owner to add, of every kind.
    from utk_curio.backend.app.projects.request_routes import requests_bp
    app.register_blueprint(requests_bp)

    # The run tables, and the cascade that deletes a project's runs with it.
    from utk_curio.backend.app.runs import models as _run_models  # noqa: F401
    from utk_curio.backend.app.runs.routes import runs_bp
    app.register_blueprint(runs_bp)
    # A dashboard viewer's runs, which need no sign-in.
    from utk_curio.backend.app.runs.viewer_routes import dashboard_runs_bp
    app.register_blueprint(dashboard_runs_bp)

    from utk_curio.backend.app.notebooks import notebooks_bp
    app.register_blueprint(notebooks_bp)

    from utk_curio.backend.app.packages import (
        packages_bp,
        seed_dev_packages,
    )
    app.register_blueprint(packages_bp)

    from utk_curio.backend.app.datasets import datasets_bp
    app.register_blueprint(datasets_bp)

    from utk_curio.backend.app.discovery import discovery_bp, media_bp
    app.register_blueprint(discovery_bp)
    app.register_blueprint(media_bp)

    from utk_curio.backend.app.scenario_catalog import scenarios_bp
    app.register_blueprint(scenarios_bp)
    try:
        from utk_curio.backend.app.discovery.infrastructure.storage import audit_folder_roots

        audit_folder_roots()
    except Exception:  # noqa: BLE001 - an audit must never stop a boot
        pass

    from utk_curio.backend.app.agents.routes.common import agents_bp
    app.register_blueprint(agents_bp)
    # Every page and prompt the agents read, rendered once, so text with a
    # marker no field defines stops the start, not a run.
    from utk_curio.backend.app.agents.domain import agent_text
    agent_text.render_at_start()

    from utk_curio.backend.app.monitor.routes import monitor_bp
    app.register_blueprint(monitor_bp)

    # A change another backend process of this start sends the owner of a
    # dataflow, outside /api (collaboration/owner_calls.py).
    from utk_curio.backend.app.collaboration.owner_calls import owner_calls_bp
    app.register_blueprint(owner_calls_bp)
    # This process's part of the monitor, which the home process of a start
    # of several asks for, outside /api (monitor/processes.py).
    from utk_curio.backend.app.monitor.processes import internal_bp as monitor_processes_bp
    app.register_blueprint(monitor_processes_bp)
    # What another backend process of this start asks the home process of a
    # photo's map tiles, outside /api (discovery/application/source_tiles.py).
    from utk_curio.backend.app.discovery.application.source_tiles import source_tiles_bp
    app.register_blueprint(source_tiles_bp)

    # The test-only DB stub endpoints for Playwright E2E tests, which let
    # Playwright seed users / projects directly without the signup form: only
    # on a test rig (CURIO_TESTING, which --testing sets) that is not
    # production. Their routes keep a guard of their own that checks both
    # (testing/routes.py, testing/every_process.py).
    if _is_dev() and _is_testing():
        from utk_curio.backend.app.testing.every_process import internal_bp as testing_internal_bp
        from utk_curio.backend.app.testing.routes import testing_bp
        app.register_blueprint(testing_bp)
        # The same changes, sent by another backend process of the start,
        # outside /api (testing/every_process.py).
        app.register_blueprint(testing_internal_bp)
    if _is_dev():
        # Copy fixture node packages into the guest user's package store on first
        # startup. See packages/application/seeding.py for the policy.
        if startup_work:
            try:
                seeded = seed_dev_packages(user_key="guest")
                if seeded:
                    app.logger.info("Seeded dev node packages: %s", ", ".join(seeded))
            except Exception:  # noqa: BLE001 - never block startup on seeding
                app.logger.exception("Package seeding failed; continuing startup")

    @app.before_request
    def short_circuit_preflight():
        if request.method == "OPTIONS":
            return _apply_cors(make_response("", 204))
        return None

    @app.after_request
    def add_cors_headers(response):
        return _apply_cors(response)

    @app.errorhandler(HTTPException)
    def handle_http_exception(err):
        """Answer with the code the exception carries, not 500.

        Registered alongside the catch-all below. Flask picks the most specific
        handler, so werkzeug's own NotFound/MethodNotAllowed/Forbidden - every
        routing error, and every ``abort()`` in the app - land here instead of
        being rewritten to 500 (#279). Logged at warning: a refusal is a normal
        outcome, and burying it among real faults is what hid this.
        """
        app.logger.warning("HTTP %s on %s: %s", err.code, request.path, err)
        response = jsonify({"error": err.description or err.name})
        response.status_code = err.code or 500
        return _apply_cors(response)

    @app.errorhandler(Exception)
    def handle_unhandled_exception(err):
        """Every error no route answers in words of its own ends here: no
        room on Curio's disk or within its quota, or an input or output
        error (an ``OSError`` ``ENOSPC``, ``EDQUOT`` or ``EIO``, a copy's
        ``shutil.Error`` by the first number it gathered), or SQLite's
        "database or disk is full" or "disk I/O error", as SQLite raises it
        or as SQLAlchemy wraps it (``extensions.not_written_now``), answers
        503 in words that say Curio could not finish this now and why,
        naming no path and no statement, and any other answers 500 with its
        text."""
        formatted = traceback.format_exc()
        app.logger.error("Unhandled exception: %s\n%s", err, formatted)
        # Only the catch-all, never handle_http_exception above. Every 404 and
        # 403 flows through that one, and burying real faults among routine
        # refusals is the exact mistake #279 fixed.
        from utk_curio.backend.app.monitor import errors as monitor_errors
        monitor_errors.record(
            "backend",
            summary=f"{request.method} {request.path} -> {type(err).__name__}",
            detail=formatted,
            context={"method": request.method, "path": request.path},
        )
        reason = not_written_now(err)
        if reason is None:
            response = jsonify({"error": str(err)})
            response.status_code = 500
        else:
            response = jsonify({"error": f"Curio could not finish this now: {reason}."})
            response.status_code = 503
        return _apply_cors(response)

    # Every log record without a saved key of the scope it is made in, nor
    # this Curio's own, as it is made (``common/sink_keys.py``).
    from utk_curio.backend.app.common import sink_keys
    sink_keys.install_log_scrub()

    if not app.debug and not app.testing:
        if app.config['LOG_TO_STDOUT']:
            stream_handler = logging.StreamHandler()
            stream_handler.setLevel(logging.INFO)
            app.logger.addHandler(stream_handler)
        else:
            if not os.path.exists('logs'):
                os.mkdir('logs')
            # Each process of a start of several logs to a file of its own:
            # one renames a rotating log that the others still write.
            from utk_curio.common.backend_processes import own_file
            file_handler = RotatingFileHandler(os.path.join('logs', own_file('backend.log')),
                                               maxBytes=10240, backupCount=10)
            file_handler.setFormatter(logging.Formatter(
                '%(asctime)s %(levelname)s: %(message)s '
                '[in %(pathname)s:%(lineno)d]'))
            file_handler.setLevel(logging.INFO)
            app.logger.addHandler(file_handler)

        app.logger.setLevel(logging.INFO)
        app.logger.info('Backend startup')

    # The guest cleanup and the kept outputs' sweep: timers of the process that
    # does the startup work, which first removes what reads left in the read
    # inbox when a stop cut one short (reads.py).
    if startup_work:
        from utk_curio.backend.app import reads
        reads.empty_the_inbox()
        # What a package's or a library's removal could not take back
        # (packages/repositories/left_behind.py), taken back now.
        try:
            from utk_curio.backend.app.packages.service import take_back_what_was_left
            take_back_what_was_left()
        except Exception:  # noqa: BLE001 - never block startup on a take-back
            app.logger.warning("Could not take back what removals left", exc_info=True)
        from utk_curio.backend.app.projects.tasks import start_cleanup_scheduler
        start_cleanup_scheduler(app)
        from utk_curio.backend.app.runs.kept import start_prune_scheduler
        start_prune_scheduler(app)
        # The map tiles nobody holds go, the least recently used first, down
        # to --source-tiles-max-gb (discovery/application/source_tiles.py).
        from utk_curio.backend.app.discovery.application.source_tiles import start_sweep
        start_sweep()
        # The pictures agents' turns saw go after their days
        # (agents/repositories/view_pictures.py).
        from utk_curio.backend.app.agents.service import start_picture_sweep
        start_picture_sweep(app)
        # Where each account runs as a system account of its own: the runs'
        # folders saved outputs record, opened to the editors each account
        # invited as soon as the sandbox's start hands that account's folder
        # over, and once this look is over, at each round of the kept
        # outputs' sweep for an account handed over later
        # (datasets/install/media_grants.py).
        from utk_curio.backend.app.datasets.install.media_grants import start_opening_saved_outputs
        start_opening_saved_outputs(app)

    # A run an earlier start left going was cut off when it stopped.
    with app.app_context():
        try:
            from utk_curio.backend.app.runs.service import interrupt_runs_of_other_processes

            interrupt_runs_of_other_processes()
        except Exception:  # noqa: BLE001 - before the migration that makes the tables
            db.session.rollback()

    # Every backend serves Socket.IO: the collaboration room and each open
    # dataflow's Yjs doc travel over it.
    from utk_curio.backend.config import COLLAB_NAMESPACE
    from utk_curio.backend.extensions import init_socketio
    sio = init_socketio(app)
    from utk_curio.backend.app.collaboration import dataflow_docs as _dataflow_docs
    from utk_curio.backend.app.collaboration import events as _collab_events
    _collab_events.register(sio)
    _dataflow_docs.register(sio)
    app.logger.info("Socket.IO serves namespace=%s", COLLAB_NAMESPACE)

    return app
