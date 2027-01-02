"""Test-only HTTP stubs for Playwright E2E tests.

Instead of driving the signup form through the browser, a test fixture POSTs
to ``/api/testing/stub-login`` to create (or fetch) a user + session, then
installs the returned token as a cookie on the Playwright context so the next
navigation is already authenticated. ``/api/testing/stub-project`` seeds a
workflow row owned by that user so ``/projects`` has something to render.

``/api/testing/agent-script`` is the third stub and the newest: it is the
out-of-process door to the scripted LLM provider's reply queue, so an E2E test
can drive a real agent turn against the running backend without a key or a
network. See ``app/agents/testing_provider.py``.

The blueprint is registered by ``create_app`` only on a test rig that is not
production: ``CURIO_TESTING`` set and ``CURIO_ENV != 'prod'`` (see
``backend/config.py::_is_dev``). **Every route in it checks both again**, in
:func:`_guard`.

Both factors are needed. ``CURIO_ENV`` defaults to ``"dev"``, so it alone
would mount these on any deployment whose operator never set it, and
``stub-login`` issues a valid session for an arbitrary username with no
password. ``CURIO_TESTING`` is the deliberate "this process is a test rig"
signal: ``tests/conftest.py`` exports it at import time and the e2e harness
passes it to the server subprocess it starts, so both suites see the routes and
a normal ``curio.py start`` does not. There a path under ``/api/testing``
answers as any unknown path does.

An app built with ``CURIO_TESTING`` also counts the requests it is serving
(``in_flight.py``), so ``reset-db`` can wait for the ones a test's closed page
left running before it deletes their user.

In a start of several backend processes (``--backend-processes``) a testing
route reaches the home process, since it names no dataflow. A route whose
change lives in a process's memory makes it in every process of the start
(``every_process.py``): the record clock, Curio's own LLM endpoints, the servers
it may ask for runs, the run hold, pip's behaviour, the wheelhouse's pip
settings, a broken library's import path and the monitor's histories written now
(``monitor-flush``).
``discovery-requests`` reads in every process what it asked of the recorded
Discovery corpus, and ``reset-db`` closes every process's door before it
deletes, and opens every one after. Users, projects, the shared catalog, the
package stores and the map tiles Curio has downloaded are the database and the
disk, which every process reads, so those routes act once. The scripted model's
queues are the dataflow's own process's, so ``agent-script`` is sent there by
its dataflow's key.
"""

from __future__ import annotations

import contextlib
import logging
import re
import shutil
import threading
import time
from datetime import datetime, timedelta, timezone

from flask import Blueprint, current_app, jsonify, request, send_file

from utk_curio.backend.app.common import record_clock
from utk_curio.backend import config
from utk_curio.backend.config import _is_dev, _is_testing
from utk_curio.backend.app.agents import service as agents_service
from utk_curio.backend.app.agents.domain import pictures as agent_pictures
from utk_curio.backend.app.agents.infrastructure import agent_jobs
from utk_curio.backend.app.agents.infrastructure import testing_provider
from utk_curio.backend.app.agents.infrastructure.providers import Picture
from utk_curio.backend.app.discovery.application import source_tiles
from utk_curio.backend.extensions import db
from utk_curio.backend.app.testing import every_process
from utk_curio.backend.app.testing.in_flight import REFUSAL, RESET_WAIT_SECONDS, InFlightRequests
from utk_curio.backend.app.users import repositories as user_repo
from utk_curio.backend.app.users import security
from utk_curio.backend.app.projects import services as project_services
from utk_curio.backend.app.projects.schemas import ProjectCreate
from utk_curio.backend.app.runs import jobs as run_jobs
from utk_curio.common import backend_processes


testing_bp = Blueprint("testing", __name__, url_prefix="/api/testing")

log = logging.getLogger(__name__)


@testing_bp.before_request
def _guard():
    """Refuse with 404 unless this is a dev environment *and* a test run.

    Two factors, deliberately: the two ``create_app`` checks before it
    registers this blueprint, read again here at each request, so the
    registration and this guard are two locks. ``_is_dev()`` alone is not a
    gate: ``CURIO_ENV`` defaults to ``"dev"`` (see ``backend/config.py``), so
    a deployment whose operator never sets it runs as dev. That matters more
    here than anywhere else in Curio, because ``stub-login`` below issues a
    valid session for an arbitrary username with no password, and ``reset-db``
    empties tables. Requiring ``CURIO_TESTING`` as well means the endpoints
    answer only when something deliberately said "this process is a test rig".

    ``tests/conftest.py`` exports ``CURIO_TESTING`` at import time and the e2e
    harness passes it to the server subprocess, so both suites are unaffected.

    A ``before_request`` returning a response rather than a per-handler
    ``abort(404)``: it covers every route in the blueprint including any added
    later. It was also written this way to walk past ``create_app``'s
    ``@app.errorhandler(Exception)``, which used to rewrite every
    ``HTTPException`` to a 500; that is fixed (#279) and ``abort(404)`` would
    now answer 404, but the blanket coverage is reason enough to keep it. Same
    reasoning as :func:`_scripted_guard` below.
    """
    if not _is_dev() or not _is_testing():
        return jsonify({"error": "not found"}), 404
    return None


#: Where an app built for a test rig keeps its :class:`InFlightRequests`.
_IN_FLIGHT = "curio.testing.in_flight"
#: Where a counted request keeps its token.
_IN_FLIGHT_TOKEN = "curio.testing.in_flight_token"
#: The liveness probe (``api/routes.py``), which says the backend is up. It
#: reads nothing a reset deletes, and a backend that is resetting is up.
_PROBE = "api.live"
#: The harness's own routes, which a reset neither counts nor refuses: these,
#: and the same changes another backend process of the start sends.
_HARNESS_BLUEPRINTS = (testing_bp.name, every_process.internal_bp.name)


def _count_request_in():
    """Count each request but the harness's own and the liveness probe, or
    refuse it while a reset runs.

    Refused rather than held: a request that arrives during a reset comes from
    a page whose test is over, and it would only run against the next test's
    empty database. The probe answers all the same: the shard isolation e2e
    asks it of the other shards, which reset between their own tests (#1171).
    The harness's own include the changes another backend process of the start
    sends (``every_process.py``): a reset's own close would wait for itself,
    and the call that opens the door would be refused at it.
    """
    in_flight = current_app.extensions.get(_IN_FLIGHT)
    if in_flight is None or request.blueprint in _HARNESS_BLUEPRINTS or request.endpoint == _PROBE:
        return None
    token = in_flight.enter(f"{request.method} {request.path}")
    if token is None:
        return jsonify({"error": REFUSAL}), 503
    request.environ[_IN_FLIGHT_TOKEN] = token
    return None


def _count_request_out(_exc=None):
    """Count a request out when it is done, a streamed answer included: a
    stream keeps its request open until it ends."""
    token = request.environ.pop(_IN_FLIGHT_TOKEN, None)
    in_flight = current_app.extensions.get(_IN_FLIGHT)
    if token is not None and in_flight is not None:
        in_flight.leave(token)


def _count_requests(state) -> None:
    """Give an app built for a test rig its request count.

    Decided once, when the blueprint is registered, which ``create_app`` does
    only on a test rig. ``CURIO_TESTING`` is checked here too, so an app that
    registers this blueprint without it never passes its requests through any
    of this.
    """
    if not _is_testing():
        return
    state.app.extensions[_IN_FLIGHT] = InFlightRequests()
    state.app.before_request(_count_request_in)
    state.app.teardown_request(_count_request_out)


testing_bp.record_once(_count_requests)


#: The only tables ``reset-db`` will empty. Ordered child-before-parent so the
#: deletes do not trip foreign keys.
_RESETTABLE_TABLES: tuple[str, ...] = (
    "exec_cache_entry",
    "dataflow_run_step",
    "dataflow_run",
    # A Run All reuses what was kept under a step's key: a dataflow a later
    # test makes anew under the same id must find none of an earlier test's.
    "kept_step_output",
    "project_editor",
    "project",
    "auth_attempt",
    "user_session",
    "user",
)


def _empty_spec() -> dict:
    """Default workflow spec used when a stub request omits ``spec``.

    Shape matches what ``FlowProvider`` / ``save_project`` expects when a
    brand-new workflow is persisted: an empty dataflow with no nodes or
    edges. Good enough for "/projects lists this project" assertions.

    The name belongs inside ``dataflow``, not beside it. A top-level ``name``
    with no ``dataflow.name`` is the footgun described in this suite's README:
    ``loadParsedTrill`` calls ``setWorkflowName(undefined)``, and the canvas's
    next save then posts ``name: undefined`` and is rejected. Kept alongside
    the inner one because ``execution/workflow_spec.py`` still reads the
    top-level field. Validated against ``docs/schemas/trill.v1.json`` by
    test_projects/test_trill_schema.py.
    """
    return {
        "name": "StubbedWorkflow",
        "dataflow": {
            "name": "StubbedWorkflow",
            "nodes": [],
            "edges": [],
            "task": "",
            "timestamp": 0,
            "provenance_id": "StubbedWorkflow",
        },
    }


@testing_bp.route("/<path:_ignored>", methods=["OPTIONS"])
@testing_bp.route("/", methods=["OPTIONS"], defaults={"_ignored": ""})
def testing_preflight(_ignored):
    return "", 204


@testing_bp.route("/stub-login", methods=["POST"])
def stub_login():
    """Create-or-find a user + issue a session token.

    Body (JSON):
      * ``username`` – required; looked up first, created if missing.
      * ``name`` – display name, required when creating.
      * ``password`` – optional; used only when *creating* the user, so the
        normal ``/api/auth/signin`` form works for the same account in
        follow-up test steps. It is never applied to an account that already
        exists: rewriting a stored hash from an unauthenticated endpoint is an
        account takeover, and no test needs it.
      * ``email`` – optional.

    Response: same shape as ``/api/auth/signup`` / ``/api/auth/signin``
    (``{"user": {...}, "token": "..."}``). Callers install ``token`` as the
    ``session_token`` cookie and the SPA is immediately authenticated.
    """
    body = request.get_json(silent=True) or {}
    username = (body.get("username") or "").strip()
    name = (body.get("name") or "").strip() or username
    password = body.get("password") or None
    email = body.get("email") or None
    if not username:
        return jsonify({"error": "username is required"}), 400

    user = user_repo.user_by_identifier(username)
    created = False
    if user is None:
        user = user_repo.create_user(
            username=username,
            name=name,
            email=email,
            password_hash=(
                security.hash_password(password) if password else None
            ),
            type="programmer",
        )
        created = True

    session = user_repo.create_session(user.id)
    return (
        jsonify(
            {
                "user": {
                    "id": user.id,
                    "username": user.username,
                    "name": user.name,
                    "email": user.email,
                    "profile_image": user.profile_image,
                    "type": user.type,
                    "is_guest": user.is_guest,
                },
                "token": session.token,
                "created": created,
            }
        ),
        200,
    )


@testing_bp.route("/dataset-paths", methods=["POST"])
def dataset_paths():
    """Resolve ``curio_data_path("<id>")`` calls the way execution does.

    For the e2e ground-truth harness. It computes each workflow's expected
    output by POSTing node code straight to the sandbox's ``/exec`` (bypassing
    the backend on purpose, so the comparison is independent and DuckDB keeps a
    single writer), which means it also has to supply the ``dataset_paths``
    mapping ``/processPythonCode`` would normally attach.

    It used to build that mapping itself, by scanning the committed
    ``datasets/`` tree in the *pytest process*. That works only while the
    sandbox shares a filesystem with the test runner. Under
    ``CURIO_E2E_USE_EXISTING`` against a compose stack it does not: the harness
    sent host paths like ``/home/runner/work/curio/curio/datasets/...`` to a
    sandbox that sees the same files at ``/app/datasets/...``, and every
    example whose loader resolves a dataset by id died on FileNotFoundError.

    Resolving here fixes that by construction — the answer is computed in the
    process that shares a filesystem with the sandbox — and it reuses
    ``node_exec.resolve_dataset_paths``, so the harness and the real execution
    path cannot drift.

    Body (JSON):
      * ``code`` – node source to scan for literal ``curio_load_data`` /
        ``curio_data_path`` / ``curio_load_collection`` calls.
      * ``username`` – optional; resolve as this user, for ids that live in an
        account store. Omitted means hub datasets only, which is what the
        curated examples use. Ignored without sign-in (``CURIO_NO_AUTH``),
        where the browser runs every node as the shared guest.
      * ``dataflow_id`` – optional, forwarded to the catalog listing.
      * ``nodeType``: optional, the node's type, for ``packageModules``.
      * ``filePath``, ``dataType`` and ``inputSlots``: optional, the node's
        input as ``/exec`` takes it, on which a photo of map tiles may come in.

    Response: ``{"paths": {"<id>": "<absolute path>"}, "formats": {...},
    "collections": {...}, "mediaDir": ..., "models": {...},
    "modelWeights": {...}, "packageModules": ..., "tiles": {...},
    "tilesRefused": ..., "serverRuns": {...}, "serverRunsRefused": ...}``:
    ``paths`` with each folder and file outside Curio
    the code names, by its own path (``named_paths.in_code``), ``formats`` as
    ``/processPythonCode`` sends them for ``curio_load_data``, ``collections``
    and ``mediaDir`` as ``resolve_exec_collections`` gives them for
    ``curio_load_collection`` calls, ``models`` as ``node_exec.resolve_models_for``
    does for ``curio_load_model`` calls, from that user's package store, and
    ``modelWeights`` as ``node_exec.resolve_fetched_weights_for`` does for
    them, ``packageModules`` as
    ``node_exec.resolve_package_modules`` does for the node's package, as
    that user or the shared guest, ``documentRules`` as
    ``node_exec.resolve_document_rules`` does for a node whose document runs,
    and ``tiles`` as ``run_tiles.look`` finds and
    brings them for ``curio_load_tiles`` calls, or ``tilesRefused``, what the
    node would say instead, and so ``serverRuns`` and ``serverRunsRefused`` of
    its ``curio_load_runs`` calls, whose servers are sent no run. Ids that do not
    resolve are simply absent, matching production's fail-open behaviour.
    """
    from flask import g

    from utk_curio.backend.app.datasets.infrastructure import left_out_files
    from utk_curio.backend.app.discovery.application.exec_collections import (
        read_account_for,
        resolve_exec_collections,
    )
    from utk_curio.backend.app.execution import named_paths, run_servers, run_starter, run_tiles
    from utk_curio.backend.app.execution.node_exec import (
        parse_input_slots,
        read_setup,
        resolve_dataset_paths,
        resolve_document_rules,
        resolve_fetched_weights_for,
        resolve_models_for,
        resolve_package_modules,
    )
    from utk_curio.backend.app.common.user_storage import GUEST_KEY
    from utk_curio.backend.app.packages.service import package_of_node
    from utk_curio.backend.app.projects.services import _user_dir_key

    body = request.get_json(silent=True) or {}
    code = body.get("code") or ""
    if not isinstance(code, str):
        return jsonify({"error": "code must be a string"}), 400

    username = (body.get("username") or "").strip()
    # Without sign-in every request the browser makes is the shared guest's,
    # whichever account a test created, so that is whom execution resolves as.
    if config.CURIO_NO_AUTH:
        username = ""
    g.user = user_repo.user_by_identifier(username) if username else None

    formats: dict = {}
    paths = resolve_dataset_paths(code, body.get("dataflow_id"), g.user, formats)
    paths.update((path, path) for path in named_paths.in_code(code))
    user_key = _user_dir_key(g.user) if g.user is not None else GUEST_KEY
    collections, media_dir = resolve_exec_collections(
        code, user_key, user=g.user, dataflow_id=body.get("dataflow_id"),
    )
    models = resolve_models_for(code, user_key)
    model_weights = resolve_fetched_weights_for(code, user_key) if models else {}
    package_modules = resolve_package_modules(body.get("nodeType"), user_key, body.get("dataflow_id"))

    def named_on(slot: int):
        return run_tiles.stored_on(
            slot, body.get("filePath"), body.get("dataType"), parse_input_slots(body.get("inputSlots")))

    def first_row(slot: int):
        name = named_on(slot)
        return run_tiles.read_first_row(name, session_id=None, account=read_account_for(g.user)) if name else None

    def setup_on(slot: int):
        name = named_on(slot)
        return name, read_setup(name, session_id=None, account=read_account_for(g.user)) if name else {}

    photos = run_tiles.photos_for(g.user, body.get("dataflow_id"), run_starter.of(g.user))
    with left_out_files.downloading():
        brought = run_tiles.look(code, first_row=first_row, photos=photos).bring()
        runs = run_servers.bring(
            code, setup_on, **package_of_node(user_key, body.get("nodeType"), body.get("dataflow_id")))
    return jsonify({
        "paths": paths, "formats": formats, "collections": collections, "mediaDir": media_dir,
        "models": models, "modelWeights": model_weights, "packageModules": package_modules,
        "documentRules": resolve_document_rules(body.get("nodeType"), user_key, body.get("dataflow_id")),
        "tiles": brought.tiles, "tilesRefused": str(brought.refused) if brought.refused else None,
        "serverRuns": runs.handed, "serverRunsRefused": runs.refused,
    }), 200


def _signed_in_as(account) -> bool:
    """Whether a test signed in as *account*."""
    from utk_curio.backend.app.users.models import UserSession

    return UserSession.query.filter_by(user_id=account.id).first() is not None


def _emptied(tables: list, kept: int | None) -> list[str]:
    """Empty each of *tables*, but for the account *kept*, Curio's own, and
    the dataflows it ships, when it is not None; the tables emptied."""
    from utk_curio.backend.app.projects.models import Project
    from utk_curio.backend.app.projects.seed import shipped_sources
    from utk_curio.backend.app.users.models import User

    going = {} if kept is None else {
        "user": User.query.filter(User.id != kept),
        "project": Project.query.filter(db.or_(Project.user_id != kept, Project.id.notin_(list(shipped_sources())))),
    }
    truncated = []
    for table in tables:
        with contextlib.suppress(Exception):
            if table in going:
                going[table].delete(synchronize_session=False)
            else:
                db.session.execute(db.text(f'DELETE FROM "{table}"'))
            truncated.append(table)
    return truncated


def _clear_test_user_stores(kept: int | None) -> list[str]:
    """Delete the on-disk trees that :func:`reset_db`'s truncate would orphan,
    but that of the account *kept*, whose row stays, with the dataflows it
    ships.

    The work lives in ``common.user_storage.clear_test_stores`` so the e2e
    harness's own truncate path can call it without going through HTTP (#308);
    see its docstring for why leaving the stores behind is a trap.

    The blueprint guard already requires ``CURIO_TESTING``, but this deletes
    user data, so it re-checks rather than trusting a caller to have been
    routed correctly.
    """
    from utk_curio.backend.app.common.user_storage import clear_test_stores
    from utk_curio.backend.app.projects.seed import shipped_sources

    if not _is_testing():  # pragma: no cover - the blueprint guard precedes us
        return []
    return clear_test_stores() if kept is None else clear_test_stores(str(kept), shipped_sources())


def _job_name(job) -> str:
    """A job as a reset names it: its kind and id, an agent job's execution
    id or a run's id."""
    return f"{job.kind} {job.job_id}"


def _wait_for_jobs(jobs: list, timeout: float) -> list[str]:
    """Wait up to *timeout* seconds for *jobs* to end, each with what waited
    for its end, which its end runs (``Job.after_the_end``), and name those
    still running."""
    deadline = time.monotonic() + timeout
    for job in jobs:
        if job.thread is not None:
            job.thread.join(max(deadline - time.monotonic(), 0.0))
        # Read once the job's own thread ended, which starts it.
        after = getattr(job, "after_the_end", None)
        if after is not None:
            after.join(max(deadline - time.monotonic(), 0.0))
    return sorted(_job_name(job) for job in jobs if job.live)


def _wait_for_waits(threads: list, timeout: float) -> list[str]:
    """Wait up to *timeout* seconds for *threads*, each running what a wait
    for a job's end or for a place waited for, as a pick's build does
    (``agent_jobs.waits_running``), which starts no job, sets no wait and
    writes nothing a test reads once a reset began; name those still
    running, each as a wait with its thread's name."""
    deadline = time.monotonic() + timeout
    here = threading.current_thread()
    others = [thread for thread in threads if thread is not here]
    for thread in others:
        thread.join(max(deadline - time.monotonic(), 0.0))
    return sorted(f"wait {thread.name}" for thread in others if thread.is_alive())


def _with_those_since(known: list, found: list) -> list:
    """*known*, and the jobs of *found* it does not hold, by id."""
    ids = {job.job_id for job in known}
    return known + [job for job in found if job.job_id not in ids]


def _agent_jobs_stopped(solves: list, turns: list) -> tuple[list, list]:
    """The agent jobs and the chat turns live now, with *solves* and
    *turns*, those a reset listed before: each stopped as the user's Stop
    does, before the reset waits, since a page's stream of a job is a
    request in flight until the job ends; the turns' scripted holds released
    and their waiting asks withdrawn first, so none starts; and nothing that
    waits for their ends runs, nor any wait for a place, as a pick's build
    that waits for a Solve would start a job after it. From the first list
    on, no agent job starts in this process until the reset ends
    (``agent_jobs.a_reset_begins``); listed again once the requests in
    flight ended, they hold a job a request registered or a turn it asked
    for meanwhile."""
    solves = _with_those_since(solves, agents_service.stop_agent_jobs())
    turns = _with_those_since(turns, agents_service.stop_turns())
    agent_jobs.forget_waits(solves + turns)
    return solves, turns


def _runs_going(known: list) -> list:
    """*known*, and every other run this process holds that is still going: a
    dataflow's run is stopped as the user's Stop stops it
    (``runs/service.stop_runs``), so it starts no node after those it runs; a
    dashboard viewer's run, which has no stop, is only waited for."""
    from utk_curio.backend.app.runs import service as runs_service
    from utk_curio.backend.app.runs import viewer as viewer_runs

    found = {job.job_id: job for job in known}
    for job in runs_service.stop_runs() + viewer_runs.REGISTRY.live_jobs():
        found.setdefault(job.job_id, job)
    return list(found.values())


def _still_going(job) -> str:
    """A run a reset found still going, as its refusal names it: its kind, id
    and dataflow, and for a dataflow's run the nodes it runs."""
    name = f"{_job_name(job)} of dataflow {job.project_id}"
    if job.kind != "run":
        return name
    try:
        from utk_curio.backend.app.runs.models import DataflowRunStep

        running = DataflowRunStep.query.filter_by(run_id=job.job_id, status="running").all()
    except Exception:  # noqa: BLE001 - the refusal names the run either way
        running = []
    if running:
        name += ", running " + ", ".join(f"{step.label or step.node_id} ({step.node_id})" for step in running)
    return name


def _wait_for_runs(runs: list, timeout: float) -> list[str]:
    """Wait up to *timeout* seconds for *runs* to end, and name those still
    going (:func:`_still_going`). A run's thread ends only once each node it
    sent has come back from the sandbox, so a run that ended runs nothing
    there any more."""
    _wait_for_jobs(runs, timeout)
    for job in runs:
        if job.kind == "run" and not job.live:
            # A run that ended between the look and the stop leaves its flag.
            run_jobs.drop_cancel_flag(job.job_id)
    return sorted(_still_going(job) for job in runs if job.live)


def _in_flight() -> InFlightRequests:
    """This app's count of the requests it serves; an app built outside a test
    rig counts none, and a reset there waits for nothing."""
    in_flight = current_app.extensions.get(_IN_FLIGHT)
    return in_flight if in_flight is not None else InFlightRequests()


#: What a process's part of a reset names: the requests, agent jobs and runs it
#: waited for and those still going after the wait.
_WAIT_LISTS = ("waited_for", "still_running", "agent_jobs", "agent_jobs_still_running", "runs", "runs_still_going")


@every_process.step("reset.close")
def _closed_for_a_reset(_arguments: dict) -> dict:
    """This process's part of a reset before anything is deleted: its door
    closed to every new request but the liveness probe, its runs stopped as
    the user's Stop does and the run hold released, its agent jobs and chat
    turns stopped, with nothing left to run once they end, and no agent job
    started in it until ``reset.open`` (``agent_jobs.a_reset_begins``). Then
    the requests running when the door closed are waited for; the jobs and
    turns are listed again, as a request in flight may have registered a
    job or asked a turn meanwhile; what a wait for a job's end or for a
    place runs, as a pick's build does, is waited for, since it starts no
    job, sets no wait and writes nothing once the reset began
    (``agent_jobs.waits_running``); a job registered that never started is
    taken back, as none may start any more (``agent_jobs.take_back_unstarted``);
    and the jobs, what their ends already started, and the runs are waited
    for, all within ``RESET_WAIT_SECONDS``. What the process knows of map
    tiles is forgotten twice (``source_tiles.forget``): first, so that no call
    waits for one any more, and once all has ended, for what was asked for
    meanwhile. What it waited for and what is still going, by name
    (:data:`_WAIT_LISTS`), a wait still running among the agent jobs by its
    thread's name, and how long it waited. The door stays closed until
    ``reset.open``."""
    in_flight = _in_flight()
    waited_for = in_flight.close()
    try:
        # Stopped before the hold goes, so a run the last test left going
        # starts no node after those it runs, a held one included.
        runs = _runs_going([])
        # A hold a failed test left standing would stop the next test's runs,
        # and a held run's stream would hold this reset for the whole wait.
        run_jobs.set_hold(False)
        source_tiles.forget()
        solves, turns = _agent_jobs_stopped([], [])
        if waited_for:
            log.info("reset-db waits for %d request(s) in flight: %s",
                     len(waited_for), ", ".join(waited_for))
        if solves or turns:
            log.info("reset-db stops %d agent job(s): %s",
                     len(solves) + len(turns), ", ".join(map(_job_name, solves + turns)))
        if runs:
            log.info("reset-db stops %d run(s): %s", len(runs), ", ".join(map(_job_name, runs)))
        started = time.monotonic()

        def _left() -> float:
            return RESET_WAIT_SECONDS - (time.monotonic() - started)

        still_running = in_flight.drain(RESET_WAIT_SECONDS)
        # And a run a request in flight started after the door closed.
        runs = _runs_going(runs)
        solves, turns = _agent_jobs_stopped(solves, turns)
        waits_still_running = _wait_for_waits(agent_jobs.waits_running(), _left())
        taken_back = agent_jobs.take_back_unstarted(solves)
        if taken_back:
            log.info("reset-db takes back %d agent job(s) that never started: %s",
                     len(taken_back), ", ".join(map(_job_name, taken_back)))
        stopped_jobs = solves + turns
        jobs_still_running = sorted(_wait_for_jobs(stopped_jobs, _left()) + waits_still_running)
        runs_still_going = _wait_for_runs(runs, _left())
        source_tiles.forget()
        waited_seconds = round(time.monotonic() - started, 3)
    except BaseException:
        agent_jobs.a_reset_ends()
        in_flight.open()
        raise
    if still_running:
        log.warning("reset-db waited %.1f s and resets under %d request(s) still running: %s",
                    waited_seconds, len(still_running), ", ".join(still_running))
    elif waited_for:
        log.info("reset-db waited %.2f s for %s", waited_seconds, ", ".join(waited_for))
    if jobs_still_running:
        log.warning("reset-db waited %.1f s and resets under %d agent job(s) and wait(s) still running: %s",
                    waited_seconds, len(jobs_still_running), ", ".join(jobs_still_running))
    return {
        "waited_for": waited_for,
        "waited_seconds": waited_seconds,
        "still_running": still_running,
        "agent_jobs": sorted(map(_job_name, stopped_jobs)),
        "agent_jobs_still_running": jobs_still_running,
        "runs": sorted(map(_job_name, runs)),
        "runs_still_going": runs_still_going,
    }


@every_process.step("reset.open")
def _opened_after_a_reset(arguments: dict) -> dict:
    """This process's door open again after a reset, and its agent jobs free
    to start again (``agent_jobs.a_reset_ends``). With ``restore``, after a
    reset that deleted, its record clock, its LLM endpoints and its servers for
    runs are put back first: a clock a failed test left set would date the next
    test's records, and a stand-in endpoint would offer the next test Curio's
    models. ``run_server`` false leaves the servers for runs."""
    if arguments.get("restore"):
        record_clock.set_now(None)
        _restore_llm_deployment()
        if arguments.get("run_server", True):
            _run_servers_here({})
            _stop_run_server()
    agent_jobs.a_reset_ends()
    _in_flight().open()
    return {}


def _merged_waits(answers: dict) -> dict:
    """What every process's part of a reset waited for and left going
    (``reset.close``), as one reset names it: each list as one, sorted, and
    the longest wait, since the processes waited at the same time."""
    merged = {key: sorted(name for answer in answers.values() for name in answer.get(key) or [])
              for key in _WAIT_LISTS}
    merged["waited_seconds"] = max((answer.get("waited_seconds") or 0.0 for answer in answers.values()),
                                   default=0.0)
    return merged


def _open_after_a_reset(restore: bool, *, run_server: bool = True) -> str | None:
    """Every process's door open again (``reset.open``): None, or why some
    process's may not be."""
    arguments = {"restore": restore, **({} if run_server else {"run_server": False})}
    try:
        every_process.everywhere("reset.open", arguments)
    except every_process.NotEveryProcess as exc:
        log.error("reset-db could not open every backend process after it: %s", exc)
        return str(exc)
    return None


@testing_bp.route("/reset-db", methods=["POST"])
def reset_db():
    """Truncate mutable tables so the next test starts with a clean slate.

    Called by the ``e2e_clean_db`` fixture over HTTP when the test process
    cannot reach the backend's sqlite file directly (e.g.
    ``CURIO_E2E_USE_EXISTING=1`` pointing at a separately-started server
    whose DB path differs from what ``conftest.py`` resolves).

    Body (JSON, all optional):
      * ``tables`` – subset of the mutable set to truncate. Anything outside
        that set is refused rather than executed: the name goes into raw SQL,
        and "which tables may a test wipe" is a decision for this module, not
        for the request body.
      * ``stores`` – default ``true``. Also delete the per-user files under
        ``.curio/test/``, which the truncate would otherwise orphan onto the
        ids it is about to free. Pass ``false`` only to inspect what a previous
        test left behind; a test that skips it is asking to inherit it.
      * ``run_server``: default ``true``. Also stop the server of runs a test
        started (:func:`run_server`). With ``false`` it goes on, as a real one
        does while Curio is emptied, until the next reset.

    Curio's own account stays, with the dataflows it ships and their files,
    which a start of the rig made and every account's gallery lists: making
    them again takes seconds. A dataflow a test gave it (:func:`stub_project`)
    goes. A test that signed in as Curio, which alone changes one it ships,
    may have left none of them as a start did: the account goes with the
    rest, and on a rig started with the examples is made again as a start
    makes it.

    Before it deletes anything, it refuses new requests but the liveness probe
    (503) and waits, up to ``RESET_WAIT_SECONDS``, for the ones already
    running, so none of them outlives its user (``in_flight.py``). One still
    running after that is named in ``still_running`` and in the log, and the
    reset goes ahead.

    The agent jobs still running are stopped first, as the user's Stop does,
    and waited for within the same bound: a Solve session keeps making passes
    until its deadline, so the test that started one can end with it running,
    and its calls would take the replies the next test scripts. So are chat
    turns, which run as jobs too: every scripted hold released, every waiting
    ask withdrawn, every running turn stopped. One still running after the
    wait is named in ``agent_jobs_still_running``. From the moment the jobs
    are listed until the reset ends, no agent job starts in the process,
    whether a request in flight or a wait asks for it (503), and none ever
    starts from a wait begun before the reset, such as a pick's build that
    waited for a Solve's end or for a place (``agent_jobs.a_reset_begins``):
    such a build starts nothing, sets no new wait and leaves its Finder's
    record as it is. Once the requests in flight are waited for, the jobs
    and turns are listed again and stopped, the builds still running are
    waited for within the same bound, and one past it is named in
    ``agent_jobs_still_running`` as a wait, by its thread's name. A job
    registered that never started is taken back, since nothing may start
    it any more (``agent_jobs.take_back_unstarted``), and is named nowhere
    as running.

    Runs on the server are stopped before all of that, as the user's Stop
    does, and before a hold is released: a test can end with its run going,
    and the node it runs would hold the sandbox into the next test while its
    steps were written into the emptied tables. A dashboard viewer's run has
    no stop and is only waited for. Each is waited for within the same bound,
    and nothing is reset under one: a run still going after the wait is
    named, with the nodes it runs, in ``runs_still_going`` and in an error in
    the log, and the answer is 409 with nothing deleted. The next reset stops
    and waits for it again.

    In a start of several backend processes, every process does all of that
    at the same time (``reset.close``), and the rows are deleted only once
    every one has closed with no run going; then every process opens again
    (``reset.open``), whatever came of the reset. A process that could not
    close stops the reset: the answer is 502 with nothing deleted.

    Response: ``{"truncated": [...], "stores_cleared": [...], "waited_for":
    [...], "waited_seconds": n, "still_running": [...], "agent_jobs": [...],
    "agent_jobs_still_running": [...], "runs": [...], "runs_still_going":
    []}``, each request named by its method and path, each agent job by its
    kind and execution id, each run by its kind and id, those of every
    process together. A 409 has the same shape with an ``error`` and the runs
    still going, and no ``truncated`` or ``stores_cleared``.
    """
    body = request.get_json(silent=True) or {}
    requested = body.get("tables")
    if requested is None:
        tables = list(_RESETTABLE_TABLES)
    else:
        if not isinstance(requested, list):
            return jsonify({"error": "tables must be a list"}), 400
        unknown = [t for t in requested if t not in _RESETTABLE_TABLES]
        if unknown:
            return (
                jsonify(
                    {
                        "error": f"not resettable: {', '.join(map(str, unknown))}",
                        "allowed": list(_RESETTABLE_TABLES),
                    }
                ),
                400,
            )
        tables = requested

    try:
        closed, unclosed = every_process.everywhere("reset.close"), {}
    except every_process.NotEveryProcess as exc:
        closed, unclosed = exc.answers, exc.problems
    waited = _merged_waits(closed)
    answer, status, restore = {}, 200, False
    try:
        going = waited["runs_still_going"]
        if unclosed:
            # Never while a process may still serve: what it writes next
            # would land in the next test's tables.
            why = "; ".join(unclosed[number] for number in sorted(unclosed))
            log.error("reset-db did not reset: not every backend process closed for it: %s", why)
            answer, status = {"error": f"Did not reset: not every backend process closed for it: {why}",
                              **waited}, 502
        elif going:
            # Never under a live run: its next write would land in the next
            # test's tables, and its node would hold the next test's sandbox.
            log.error("reset-db did not reset: %d run(s) still going after %.1f s: %s",
                      len(going), waited["waited_seconds"], "; ".join(going))
            answer, status = {"error": (f"Did not reset: {len(going)} run(s) still going "
                                        f"after {waited['waited_seconds']:.1f} s: {'; '.join(going)}"),
                              **waited}, 409
        else:
            curio = user_repo.curio_account()
            again = curio is not None and {"user", "project"} <= set(tables) and _signed_in_as(curio)
            kept = curio.id if curio is not None and not again else None
            truncated = _emptied(tables, kept)
            db.session.commit()
            stores_cleared = _clear_test_user_stores(kept) if body.get("stores", True) else []
            if again and config._env_flag("CURIO_SEED_EXAMPLES"):
                from utk_curio.backend.app.projects.seed import seed_curio

                seed_curio()
            restore = True
            answer = {"truncated": truncated, "stores_cleared": stores_cleared, **waited}
    finally:
        unopened = _open_after_a_reset(restore, run_server=body.get("run_server", True) is not False)
    if unopened:
        return jsonify({**answer, "error": f"Not every backend process opened after the reset: {unopened}"}), 502
    return jsonify(answer), status


def _not_every_process(exc: every_process.NotEveryProcess):
    """A change some backend process of the start did not take: 502, naming
    each."""
    log.error("[every-process] not every backend process took %s: %s", exc.name, exc)
    return jsonify({"error": f"Not every backend process took it: {exc}"}), 502


@every_process.step("run-hold")
def _run_hold_here(arguments: dict) -> dict:
    """This process's run hold, set to ``hold`` when *arguments* name it, else
    read: whether it holds, and how many nodes wait at it."""
    if "hold" in arguments:
        held = bool(arguments["hold"])
        return {"held": held, "waiting": run_jobs.set_hold(held)}
    return run_jobs.hold_state()


@testing_bp.route("/run-hold", methods=["GET", "POST"])
def run_hold():
    """Hold runs on the server before each node they execute, or release them.

    The server-side twin of holding a page's node requests (``run_all.py``): a
    run started by the canvas executes on the server, out of the page's reach.
    A run executes in its dataflow's process, so the hold is every process's,
    and the nodes waiting are counted in every process.

    Body (POST): ``{"hold": true}`` or ``{"hold": false}``.
    Response: ``{"held": bool, "waiting": n}``. ``waiting`` is how many nodes
    wait right now; on a release, how many it let go.
    """
    arguments: dict = {}
    if request.method == "POST":
        body = request.get_json(silent=True) or {}
        if not isinstance(body.get("hold"), bool):
            return jsonify({"error": "hold must be true or false"}), 400
        arguments = {"hold": body["hold"]}
    try:
        answers = every_process.everywhere("run-hold", arguments)
    except every_process.NotEveryProcess as exc:
        return _not_every_process(exc)
    held = arguments["hold"] if arguments else all(answer.get("held") for answer in answers.values())
    return jsonify({"held": held, "waiting": sum(int(answer.get("waiting") or 0) for answer in answers.values())}), 200


def _iso(moment: datetime) -> str:
    return moment.isoformat().replace("+00:00", "Z")


@every_process.step("clock")
def _clock_here(arguments: dict) -> dict:
    """This process's record clock as the process the call reached set its
    own: ``offsetMicroseconds`` from the system clock and running, or
    standing at ``stoppedAt``. Its time now."""
    stopped_at = arguments.get("stoppedAt")
    if stopped_at:
        record_clock.set_now(datetime.fromisoformat(str(stopped_at).replace("Z", "+00:00")), stopped=True)
    else:
        record_clock.set_offset(timedelta(microseconds=int(arguments.get("offsetMicroseconds") or 0)))
    return {"now": _iso(record_clock.utc_now())}


@testing_bp.route("/clock", methods=["POST", "DELETE"])
def clock():
    """Set the clock catalog records are stamped with (``common/record_clock.py``).

    The server-side twin of Playwright's page clock: an e2e test that
    photographs catalog ages runs its browser on a fixed date, and this puts
    the records it makes on the same date, so they read "1m ago" beside the
    shipped items' fixed dates. Every backend process's clock reads the same.

    Body (POST): ``{"now": "<ISO 8601 time with a zone>", "stopped": false}``.
    The clock reads that time now and runs on from it; with ``stopped`` true it
    stands at that time, so everything the test makes reads it to the second,
    a node's runs on the server too. ``DELETE`` puts it back on the system
    clock, as ``reset-db`` does.
    Response: ``{"now": "<the record clock's time>"}``.
    """
    arguments: dict = {"offsetMicroseconds": 0}
    if request.method == "POST":
        body = request.get_json(silent=True) or {}
        raw = body.get("now")
        try:
            moment = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        except ValueError:
            moment = None
        if moment is None or moment.tzinfo is None:
            return jsonify({"error": "now must be an ISO 8601 time with a zone"}), 400
        stopped = body.get("stopped", False)
        if not isinstance(stopped, bool):
            return jsonify({"error": "stopped must be true or false"}), 400
        if stopped:
            arguments = {"stoppedAt": _iso(moment.astimezone(timezone.utc))}
        else:
            offset = moment.astimezone(timezone.utc) - datetime.now(timezone.utc)
            arguments = {"offsetMicroseconds": offset // timedelta(microseconds=1)}
    try:
        every_process.everywhere("clock", arguments)
    except every_process.NotEveryProcess as exc:
        return _not_every_process(exc)
    return jsonify({"now": _iso(record_clock.utc_now())}), 200


#: The deployment's LLM endpoints as they were before ``/llm-deployment`` set
#: stand-ins, or None while none are set.
_llm_deployment_saved: tuple | None = None


def _restore_llm_deployment() -> None:
    global _llm_deployment_saved
    from utk_curio.backend import config as settings

    saved, _llm_deployment_saved = _llm_deployment_saved, None
    if saved is not None:
        settings.DEFAULT_LLM_ENDPOINTS = saved
        _monitor_lists_changed()


def _monitor_lists_changed() -> None:
    """/monitor's rows list this Curio's endpoints anew at the next request,
    rather than within the minute their lists are kept for
    (``monitor/status.py``), so a test sees its models at once."""
    from utk_curio.backend.app.monitor import status as monitor_status_store

    monitor_status_store.forget_lists()


#: What the scripted stand-in's model may be named: a model id's characters.
_SCRIPTED_MODEL = re.compile(r"[\w.:-]{1,64}")


def _stand_in_endpoints(arguments: dict) -> tuple:
    """The endpoints *arguments* name: the scripted one (``scripted``), its
    model ``scripted`` or the one ``model`` names, or those of an endpoint
    file's text (``file``), read as the launch reads the file;
    ``EndpointFileError`` for a text the launch would refuse."""
    from utk_curio.common import llm_endpoint

    if arguments.get("scripted") is True:
        model = arguments.get("model") or "scripted"
        return (llm_endpoint.Endpoint(name="Scripted", api_type="testing", base_url="",
                                      api_key="scripted", models=(model,)),)
    return llm_endpoint.parse_endpoints(str(arguments.get("file") or ""), "the test's endpoint file")


@every_process.step("llm-deployment")
def _llm_deployment_here(arguments: dict) -> dict:
    """This process's own LLM endpoints: the stand-ins *arguments* name, or
    with ``restore`` the launch's back, which /monitor's rows list at the
    next request. What it offers now."""
    global _llm_deployment_saved
    from utk_curio.backend import config as settings

    if arguments.get("restore"):
        _restore_llm_deployment()
    else:
        endpoints = _stand_in_endpoints(arguments)
        if _llm_deployment_saved is None:
            _llm_deployment_saved = tuple(settings.DEFAULT_LLM_ENDPOINTS)
        settings.DEFAULT_LLM_ENDPOINTS = endpoints
        _monitor_lists_changed()
    return {"endpoints": [
        {"name": endpoint.name, "models": list(endpoint.models)} for endpoint in settings.DEFAULT_LLM_ENDPOINTS
    ]}


@testing_bp.route("/llm-deployment", methods=["POST", "DELETE"])
def llm_deployment():
    """Give this backend stand-in endpoints of its own, as
    ``--llm-endpoint-file`` does, or take them back, in every backend process.

    For a test of what the page is told about Curio's own models (its
    endpoints' names and models, never a host or a key), /monitor's rows
    among them, which list the new endpoints at their next request. Nothing
    is asked of an endpoint a file names: a test that sets them runs no
    agent on them, and no check runs under ``--testing``.

    Body (POST): ``{"file": "<an endpoint file's text>"}``, read as the
    launch reads the file (``llm_endpoint.parse_endpoints``), or
    ``{"scripted": true}``: the scripted provider (``testing_provider.py``)
    as this Curio's one endpoint, whose model a hosted guest's agents answer
    with, as ``/agent-script`` scripts it, named ``scripted`` or as
    ``"model"`` says, so a test can tell its requests on the monitor apart
    from every other test's. ``DELETE`` puts the launch's endpoints back, as
    ``reset-db`` does.
    Response: ``{"endpoints": [{"name", "models"}]}``, what is now offered.
    """
    from utk_curio.common import llm_endpoint

    arguments: dict = {"restore": True}
    if request.method == "POST":
        body = request.get_json(silent=True) or {}
        if body.get("scripted") is True:
            arguments = {"scripted": True}
            if "model" in body:
                model = body["model"]
                if not isinstance(model, str) or not _SCRIPTED_MODEL.fullmatch(model):
                    return jsonify({"error": "model must be a model id of letters, digits and . _ : -"}), 400
                arguments["model"] = model
        elif not isinstance(body.get("file"), str):
            return jsonify({"error": "file must be an endpoint file's text"}), 400
        else:
            arguments = {"file": body["file"]}
            # Read here first, so a text the launch would refuse reaches no process.
            try:
                _stand_in_endpoints(arguments)
            except llm_endpoint.EndpointFileError as exc:
                return jsonify({"error": str(exc)}), 400
    try:
        answers = every_process.everywhere("llm-deployment", arguments)
    except every_process.NotEveryProcess as exc:
        return _not_every_process(exc)
    return jsonify(answers[backend_processes.this_process()]), 200


#: The servers the launch gave this process to ask for runs, while a test's own
#: stands in for them, and that server, in the process that started it.
_run_servers_saved: dict | None = None
_run_server = None


@every_process.step("run-servers")
def _run_servers_here(arguments: dict) -> dict:
    """The servers this process may ask for runs: those of a servers' file's
    text (``file``), read as the launch reads the file, or the launch's own."""
    global _run_servers_saved
    from utk_curio.backend import config as settings
    from utk_curio.common import run_servers

    if "file" in arguments:
        found = run_servers.parse_servers(arguments["file"], "the test's servers file")
        if _run_servers_saved is None:
            _run_servers_saved = settings.RUN_SERVERS
        settings.RUN_SERVERS = found
    elif _run_servers_saved is not None:
        settings.RUN_SERVERS, _run_servers_saved = _run_servers_saved, None
    return {"servers": list(settings.RUN_SERVERS)}


def _stop_run_server() -> None:
    """Stop the server of runs a test started in this process, if one did."""
    global _run_server
    server, _run_server = _run_server, None
    if server is not None:
        server.close()


@testing_bp.route("/run-server", methods=["POST", "DELETE"])
def run_server():
    """A server of runs for a test, which computes nothing
    (``tests/_support/run_server.py``): the first POST starts it here, on
    127.0.0.1, and from then on every backend process may ask it, as
    ``--run-servers-file`` has it. ``DELETE`` stops it and gives back the
    launch's servers, as ``reset-db`` does.

    Body (POST), all optional and done in this order: ``start``, true to start
    every run that waits on hold, as the server's owner does; ``hours``, how many
    hours the started runs have by now; ``runs``, how single runs stand, by the
    name each came under: any of ``state``, ``hours``, ``done``, ``left_s``,
    ``says`` and ``files``, each file in base64 by its name; ``silent``, whether
    it gives no answer.
    Response: ``{"address", "asked", "runs"}``: what a person types for it, each
    request about runs it got, and the name and the state of each run it has.
    """
    global _run_server
    import base64

    from utk_curio.backend.tests._support import run_server as of_the_tests

    body = request.get_json(silent=True) or {}
    if "hours" in body and (type(body["hours"]) is not int or body["hours"] < 0):
        return jsonify({"error": "hours must be a whole number"}), 400
    try:
        if request.method == "DELETE":
            every_process.everywhere("run-servers", {})
            _stop_run_server()
            return jsonify({"address": None, "asked": [], "runs": []}), 200
        if _run_server is None:
            _run_server = of_the_tests.RunServer().listen()
            every_process.everywhere("run-servers", {"file": _run_server.section})
    except every_process.NotEveryProcess as exc:
        return _not_every_process(exc)
    if body.get("start"):
        _run_server.start()
    if "hours" in body:
        _run_server.compute(body["hours"])
    for name, now in (body.get("runs") or {}).items():
        if "files" in now:
            now = {**now, "files": {file: base64.b64decode(data) for file, data in now["files"].items()}}
        _run_server.stands(name, **now)
    if "silent" in body:
        _run_server.instead = of_the_tests.silent if body["silent"] else None
    return jsonify({"address": _run_server.name, "asked": _run_server.asked, "runs": _run_server.every_run()}), 200


@every_process.step("monitor-flush")
def _monitor_flush_here(_arguments: dict) -> dict:
    """This process's monitor histories, what each holds written now: the
    histories written. Raises naming those that could not be."""
    from utk_curio.backend.app.monitor import history as monitor_history

    written = monitor_history.flush_all()
    failed = sorted(name for name, done in written.items() if not done)
    if failed:
        raise RuntimeError(f"could not write the monitor histories {', '.join(failed)}")
    return {"written": sorted(written)}


@testing_bp.route("/monitor-flush", methods=["POST"])
def monitor_flush():
    """Write what every backend process holds of the monitor's histories now,
    rather than at its next minute (``monitor/history.py``), so a test reads
    the routes with every row its requests made.

    Response: ``{"written": [<history names>]}``, those of the process the
    call reached; 502 naming a process that could not write one.
    """
    try:
        answers = every_process.everywhere("monitor-flush")
    except every_process.NotEveryProcess as exc:
        return _not_every_process(exc)
    return jsonify(answers[backend_processes.this_process()]), 200


@every_process.step("discovery-requests")
def _discovery_requests_here(_arguments: dict) -> dict:
    """Every URL this process asked the recorded Discovery corpus for, in
    order."""
    from utk_curio.backend.app.discovery.infrastructure import transport

    return {"requests": list(transport.RECORDED_CALLS)}


@testing_bp.route("/discovery-requests", methods=["GET"])
def discovery_requests():
    """Every URL the backend asked the services of the Discovery Catalog for
    since it started, whichever of its processes asked, so a test tells what
    the backend asked a service from what a page asked it itself, such as the
    tiles of an aerial photo.

    The recorded corpus hears them (``CURIO_DISCOVERY_FIXTURES``), a URL it
    holds no answer to among them.

    Response: ``{"requests": [<URL>, ...]}``, each process's in order; 409 on
    a backend that asks the services themselves, which keeps no such list; 502
    naming a process that did not say what it asked.
    """
    from utk_curio.backend.app.discovery.infrastructure import transport

    if transport.fixture_root() is None:
        return jsonify({"error": f"this backend reads no recorded corpus: {transport.ENV_FIXTURES} is not set"}), 409
    try:
        answers = every_process.everywhere("discovery-requests")
    except every_process.NotEveryProcess as exc:
        return _not_every_process(exc)
    return jsonify({"requests": [url for number in sorted(answers) for url in answers[number]["requests"]]}), 200


@testing_bp.route("/output-session", methods=["GET"])
def output_session():
    """The kept session the output ``?name=<its id>`` is read under
    (``runs/kept.session_of``), for a test that reads outputs from the sandbox
    itself: what the runs of a saved dataflow keep is in a folder of its
    account's, where the sandbox finds it only by the session that names it.

    Response: ``{"session": <the session>}``, null for an output no kept run
    made, which the sandbox reads from its common store with none.
    """
    from utk_curio.backend.app.runs import kept

    return jsonify({"session": kept.session_of(request.args.get("name", ""))}), 200


@testing_bp.route("/output-file", methods=["GET"])
def output_file():
    """The file that keeps the output ``?name=<its id>``, its bytes as they are
    stored, for a test that compares two runs' outputs: a result's folder is
    open to Curio's own servers alone, and a test may run on another side of
    their container.

    Response: the file; 404 for an output kept in none.
    """
    from utk_curio.backend.app.datasets.infrastructure.output_paths import resolve_shared_output_path
    from utk_curio.backend.app.runs import kept

    name = request.args.get("name", "")
    path = resolve_shared_output_path(name, kept.session_of(name))
    if path is None:
        return jsonify({"error": f"no file keeps the output {name!r}"}), 404
    return send_file(path, mimetype="application/octet-stream")


@testing_bp.route("/monitor-status", methods=["POST"])
def monitor_status():
    """Set what /monitor's status row shows, as its checks keep it
    (``monitor/status.py``), for the e2e test: no check runs under
    ``--testing``. The row is a file in the monitor folder, which every
    process reads, so this acts once.

    Body (JSON): ``items``, each item's entry by its id as ``/api/monitor``'s
    ``status`` shows it (``state``, ``reason``, ``httpStatus``, ``failed``,
    ``of``, ``lastOnline``, ``lastChecked``, ``since``), a model of the AI
    row's by its id too (``llm:`` and its name, as ``status.models`` gives
    it), and ``lastRound``, an ISO time. A value that is not one an entry
    holds is dropped. ``{"items": {}}`` clears both rows.

    Response: ``{"written": true}``; 500 when the file could not be written.
    """
    from utk_curio.backend.app.monitor import status as monitor_status_store

    body = request.get_json(silent=True) or {}
    items = body.get("items") if isinstance(body.get("items"), dict) else {}
    written = monitor_status_store.put_items(items, last_round=body.get("lastRound"))
    return jsonify({"written": written}), 200 if written else 500


@testing_bp.route("/stub-project", methods=["POST"])
def stub_project():
    """Seed a project owned by an existing stub user.

    Body (JSON):
      * ``username`` – required; must already exist (use ``/stub-login``
        first).
      * ``name`` – project display name, defaults to ``"StubbedWorkflow"``.
      * ``spec`` – optional dataflow spec; defaults to an empty workflow.
      * ``description`` / ``thumbnail_accent`` – optional pass-throughs.

    Response: ``ProjectSummary``-shaped JSON for the newly created row.

    The shared guest account on a Curio with sign-in is the one every hosted
    guest signs in to, whose saves are refused
    (``services._assert_guest_can_save``): the dataflows it opens are Curio's.
    So a project asked for it is made one of Curio's
    (:func:`_seeded_as_an_example`), and a test gets an example of its own.
    """
    from utk_curio.backend.app.users.capabilities import is_hosted_guest

    body = request.get_json(silent=True) or {}
    username = (body.get("username") or "").strip()
    if not username:
        return jsonify({"error": "username is required"}), 400

    user = user_repo.user_by_identifier(username)
    if user is None:
        return jsonify({"error": f"unknown user {username!r}"}), 404

    name = body.get("name") or "StubbedWorkflow"
    spec = body.get("spec") or _empty_spec()
    description = body.get("description")
    accent = body.get("thumbnail_accent") or "peach"
    if is_hosted_guest(user):
        detail = _seeded_as_an_example(name, spec, description=description, accent=accent)
    else:
        detail = project_services.save_project(
            user, ProjectCreate(name=name, spec=spec, description=description, thumbnail_accent=accent),
        )
    return (
        jsonify(
            {
                "id": detail.id,
                "name": detail.name,
                "slug": detail.slug,
                "description": detail.description,
                "thumbnail_accent": detail.thumbnail_accent,
            }
        ),
        201,
    )


def _seeded_as_an_example(name: str, spec: dict, *, description, accent: str):
    """A dataflow of Curio's own account, which every hosted guest opens and
    every account copies, made as ``projects/seed.py`` makes each one Curio
    ships: its row, its doc made by Curio, its manifest, and the datasets it
    declares. Its row."""
    from utk_curio.backend.app.collaboration import dataflow_docs
    from utk_curio.backend.app.datasets.seed import ensure_dataflow_datasets_installed
    from utk_curio.backend.app.packages.service import ensure_user_packages_initialized
    from utk_curio.backend.app.projects import repositories as project_repo
    from utk_curio.backend.app.projects import storage
    from utk_curio.backend.app.users.services import ensure_curio_account

    curio = ensure_curio_account()
    ukey = project_services._user_dir_key(curio)
    ensure_user_packages_initialized(ukey)
    ensure_dataflow_datasets_installed(ukey, spec)
    project = project_repo.upsert_project(
        user_id=curio.id, name=name, folder_path="", description=description, thumbnail_accent=accent,
    )
    project.folder_path = str(storage.project_dir(ukey, project.id))
    dataflow_docs.create(ukey, project.id, spec, dataflow_docs.by_curio(ukey, "seed"))
    db.session.commit()
    storage.write_manifest(
        ukey, project.id, project.spec_revision, [], name=name, description=description, thumbnail_accent=accent,
    )
    return project


# ── scripted agent turns (see app/agents/testing_provider.py) ────────────────
#
# The scripted provider's FIFO lives in the backend process, so an in-process
# pytest can call push_replies directly. The E2E suite cannot: it drives a
# separate ``curio.py start`` subprocess. These three endpoints are that queue's
# door, and they are the reason an agent turn is testable end to end without a
# key, a network, or a model that answers differently twice.
#
# Behind ``_guard`` like every route here (a test rig that is not production),
# and behind ``_scripted_guard`` as well, which also asks the scripted
# provider's switch, because unlike stub-login these read prompt text back out
# of the process.


def _scripted_guard():
    """A 404 response when these routes must not exist, else ``None``.

    Returns the response rather than ``abort(404)``, matching :func:`_guard`.
    The original reason was that ``create_app``'s ``@app.errorhandler(Exception)``
    rewrote every ``HTTPException`` to a 500; since #279 an ``HTTPException``
    keeps its own code, so either form would answer 404 now. Left as-is because
    the two guards should look alike.
    """
    if not _is_dev() or not testing_provider.enabled():
        return jsonify({"error": "not found"}), 404
    return None


def _misrouted_script(attachment: str | None = None):
    """A refusal when this call to the scripted model's queues belongs to
    another backend process, else ``None``.

    The queues are each process's own, and a dataflow's turns run in the
    process that owns it. So in a start of several processes a call names the
    dataflow whose turns it scripts or reads in the ``X-Curio-Dataflow``
    header, which nginx routes by, and a process that does not own it refuses
    it (421) rather than leave the turn on the fallback reply. A script for an
    attachment's runs must name one (400). A call that names none is the
    home process's, for the calls home makes itself."""
    if backend_processes.process_count() <= 1:
        return None
    dataflow = (request.headers.get(backend_processes.ROUTE_HEADER) or "").strip()
    if not dataflow:
        if attachment:
            return jsonify({"error": (f"The replies for attachment {attachment} name no dataflow: with several "
                                      f"backend processes, send its dataflow in the {backend_processes.ROUTE_HEADER} "
                                      "header, so they reach the process that runs its turns.")}), 400
        return None
    from utk_curio.backend.app.collaboration import owner_guard

    what = f"the scripted replies for attachment {attachment}" if attachment else "the scripted model's queues"
    try:
        owner_guard.refuse(dataflow, what=what)
    except owner_guard.NotTheOwner as exc:
        return jsonify({"error": exc.description}), 421
    return None


#: A scripted node id has the shape of the uuid4 the server would mint.
_UUID_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


def _reply_entry_error(entry: object) -> str | None:
    """Why *entry* is not a scripted reply, or None when it is one: a string,
    ``{text, toolCalls, hold}`` or ``{error, status}``."""
    if isinstance(entry, str):
        return None
    if not isinstance(entry, dict):
        return "each reply must be a string or an object"
    if "error" in entry:
        if set(entry) - {"error", "status"}:
            return "an error reply takes only 'error' and 'status'"
        if not isinstance(entry["error"], str) or not isinstance(entry.get("status", 500), int):
            return "an error reply is {'error': <string>, 'status': <int>}"
        return None
    if set(entry) - {"text", "toolCalls", "hold"}:
        return "a reply object takes only 'text', 'toolCalls' and 'hold'"
    if not isinstance(entry.get("text", ""), str):
        return "'text' must be a string"
    if "hold" in entry and not (isinstance(entry["hold"], str) and entry["hold"]):
        return "'hold' must name the hold the call waits on"
    calls = entry.get("toolCalls", [])
    if not isinstance(calls, list):
        return "'toolCalls' must be a list"
    for call in calls:
        if not (
            isinstance(call, dict)
            and not set(call) - {"name", "arguments", "id"}
            and isinstance(call.get("name"), str) and call["name"]
            and isinstance(call.get("arguments", {}), dict)
            and isinstance(call.get("id", ""), str)
        ):
            return "each tool call is {'name': <string>, 'arguments': <object>, 'id': <string, optional>}"
    return None


@testing_bp.route("/agent-script", methods=["POST"])
def agent_script_push():
    """Queue scripted replies for the next agent turns.

    Body (JSON):
      * ``replies`` - list of replies, consumed in order, one per provider
        call. A multi-round run (a tool call and its follow-up) needs one entry
        per round. A reply is its text, ``{"text", "toolCalls"}`` for native
        tool calls (each ``{"name", "arguments", "id"}``, ``id`` optional), or
        ``{"error", "status"}`` for an endpoint error (see
        ``testing_provider``). ``"hold": <name>`` in a reply object keeps the
        call that takes it waiting until ``/agent-script/release`` names it.
      * ``byIntent`` - optional ``{substring: reply}``. A delegated call whose
        ``intent`` contains a key gets that reply instead of the next queued
        one (see ``testing_provider.route_by_intent``).
      * ``chatCapabilities`` - optional ``{tools, structuredOutput, pictures}``:
        what the scripted endpoint can do beyond text. ``{"tools": true}`` puts
        runs on native tools; without it they use the fenced protocol.
        ``{"pictures": true}`` sends runs the pictures ``view.picture`` sees;
        without it they get text.
      * ``nodeIds`` - optional list of uuids: the ids the next nodes an apply
        creates are given, in order (``testing_provider.push_node_ids``).
      * ``attachmentId`` - optional: the replies answer only the runs of this
        attachment, before the shared queue, so two agents working at once
        each take their own (``testing_provider.push_replies``).
      * ``reset`` - drop anything queued and captured first. Defaults to true,
        which is what a test almost always wants: a leftover reply from a
        previous test would be consumed by this one and the failure would point
        anywhere but at the cause.

    With several backend processes the ``X-Curio-Dataflow`` header names the
    dataflow whose turns the replies answer, and only the process that owns
    it queues them (:func:`_misrouted_script`); the reset is that process's.

    Response: ``{"pending": n}``
    """
    denied = _scripted_guard()
    if denied is not None:
        return denied
    body = request.get_json(silent=True) or {}
    replies = body.get("replies")
    if replies is None:
        replies = []
    if not isinstance(replies, list):
        return jsonify({"error": "'replies' must be a list"}), 400
    for entry in replies:
        problem = _reply_entry_error(entry)
        if problem:
            return jsonify({"error": problem}), 400
    by_intent = body.get("byIntent") or {}
    if not isinstance(by_intent, dict) or not all(
        isinstance(k, str) and isinstance(v, str) for k, v in by_intent.items()
    ):
        return jsonify({"error": "'byIntent' must map strings to strings"}), 400
    capabilities = body.get("chatCapabilities")
    if capabilities is not None and not (
        isinstance(capabilities, dict)
        and not set(capabilities) - {"tools", "structuredOutput", "pictures"}
        and all(isinstance(v, bool) for v in capabilities.values())
    ):
        return jsonify({"error": (
            "'chatCapabilities' is {'tools': <bool>, 'structuredOutput': <bool>, 'pictures': <bool>}"
        )}), 400
    node_ids = body.get("nodeIds") or []
    if not isinstance(node_ids, list) or not all(
        isinstance(n, str) and _UUID_RE.fullmatch(n) for n in node_ids
    ):
        return jsonify({"error": "'nodeIds' must be a list of uuids"}), 400
    attachment = body.get("attachmentId")
    if attachment is not None and not (isinstance(attachment, str) and attachment):
        return jsonify({"error": "'attachmentId' must be an attachment's id"}), 400
    misrouted = _misrouted_script(attachment)
    if misrouted is not None:
        return misrouted
    if body.get("reset", True):
        testing_provider.reset()
    testing_provider.push_replies(*replies, attachment=attachment)
    testing_provider.push_node_ids(*node_ids)
    if by_intent:
        testing_provider.route_by_intent(by_intent)
    if capabilities is not None:
        testing_provider.script_chat_capabilities(
            tools=capabilities.get("tools", False),
            structured_output=capabilities.get("structuredOutput", False),
            pictures=capabilities.get("pictures", False),
        )
    return jsonify({"pending": testing_provider.pending()}), 200


def _captured_as_json(messages: list) -> list:
    """A captured call's *messages* as JSON: each picture a message shows
    (``providers.Picture``) as ``{"picture": {mediaType, bytes, sha256,
    width, height}}``, its size, read from a PNG's header or a JPEG's, and
    its bytes' digest, never the bytes."""
    import hashlib

    from utk_curio.backend.app.discovery.application.media import jpeg_size

    def shown(picture):
        if not isinstance(picture, Picture):
            return picture
        if picture.media_type == agent_pictures.JPEG_TYPE:
            size = jpeg_size(picture.data)
        else:
            size = agent_pictures.png_size(picture.data)
        width, height = size or (0, 0)
        return {"picture": {"mediaType": picture.media_type, "bytes": len(picture.data),
                            "sha256": hashlib.sha256(picture.data).hexdigest(), "width": width, "height": height}}

    return [
        {**message, "pictures": [shown(picture) for picture in message["pictures"]]}
        if isinstance(message, dict) and isinstance(message.get("pictures"), list) else message
        for message in messages
    ]


@testing_bp.route("/agent-script", methods=["GET"])
def agent_script_read():
    """What the scripted provider was asked, and what is still queued.

    ``captured`` is one entry per provider call since the last reset, each the
    OpenAI-style ``[{"role", "content"}, ...]`` list the run composed. A
    per-agent test asserts against it that the system turn really carried that
    agent's own instruction bytes - which a reply, being scripted, can never
    show.

    A message that showed the model pictures holds them as ``pictures``, each
    ``{"picture": {mediaType, bytes, sha256, width, height}}``
    (:func:`_captured_as_json`).

    ``calls`` holds ``{configId, model}`` for each of those calls: which LLM
    configuration answered it. ``offered`` holds ``{tools, toolChoice}`` for
    each: the native tools it offered, none on the fenced protocol. ``held``,
    there only while calls wait on a hold, names each such hold with how many
    wait on it.

    Response: ``{"pending": n, "captured": [[{role, content}, ...], ...],
    "calls": [{configId, model}, ...], "offered": [{tools, toolChoice}, ...]}``,
    and ``"held": {name: n}`` while a call is held: the process's that owns
    the dataflow the ``X-Curio-Dataflow`` header names.
    """
    denied = _scripted_guard() or _misrouted_script()
    if denied is not None:
        return denied
    body = {
        "pending": testing_provider.pending(),
        "captured": [_captured_as_json(messages) for messages in testing_provider.captured()],
        "calls": testing_provider.calls(),
        "offered": testing_provider.offered(),
    }
    held = testing_provider.held()
    if held:
        body["held"] = held
    return jsonify(body), 200


@testing_bp.route("/agent-script/release", methods=["POST"])
def agent_script_release():
    """Let the calls held on a name answer (``testing_provider.release``).

    Body: ``{"hold": <name>}``. Response: ``{"held": {name: n}}``, the holds
    calls still wait on.
    """
    denied = _scripted_guard() or _misrouted_script()
    if denied is not None:
        return denied
    name = (request.get_json(silent=True) or {}).get("hold")
    if not (isinstance(name, str) and name):
        return jsonify({"error": "'hold' must name a hold"}), 400
    testing_provider.release(name)
    return jsonify({"held": testing_provider.held()}), 200


@testing_bp.route("/agent-script", methods=["DELETE"])
def agent_script_reset():
    """Drop the queue and the capture log. ``{"pending": 0}``."""
    denied = _scripted_guard() or _misrouted_script()
    if denied is not None:
        return denied
    testing_provider.reset()
    return jsonify({"pending": testing_provider.pending()}), 200


#: The default identity of the fake distribution :func:`broken_library` mints.
#: A name no index carries, so a stray ``pip install`` of it can only fail —
#: nothing here should ever reach a network, and a name collision would make
#: that hard to notice.
_BROKEN_LIB_NAME = "brokenlib"
_BROKEN_LIB_VERSION = "9.9.9"
_BROKEN_LIB_REASON = (
    "DLL load failed while importing _base: The specified procedure could not "
    "be found."
)


def _broken_lib_root():
    """Where the fake distributions live — inside the test rig's state tree."""
    from utk_curio.backend.app.common.user_storage import curio_root

    return curio_root() / "broken-libs"


@testing_bp.route("/broken-library", methods=["POST"])
def broken_library():
    """Make a library that pip considers installed, and python cannot import.

    This is the bug class the import probe exists for, and it is the one an
    E2E test cannot otherwise stage. pip reports a requirement satisfied from
    ``importlib.metadata`` alone, so a wheel whose native extension will not
    load — a rasterio built against a different GDAL is the everyday case —
    records a perfectly good version, installs "successfully", and raises the
    first time a node touches it. Every layer above reads pip's exit code as
    success.

    Reproduced here as a distribution with valid metadata over a module that
    raises on import. Byte-for-byte the same shape as the real thing, and
    deterministic and offline, which a genuinely broken wheel is not: the
    install path finds the version satisfied and SKIPS pip entirely, so nothing
    in this reaches an index.

    It lives in this process rather than in the harness because that is where
    the question is asked. ``pip_runner`` probes in a subprocess of the backend,
    so the fake has to be on the backend's ``sys.path`` (for the metadata read)
    and its ``PYTHONPATH`` (for the child that attempts the import) — neither of
    which a pytest process can reach, still less one talking to a container.
    Same reason ``dataset-paths`` and ``package-store`` resolve here.

    Body (JSON):
      * ``action``  – ``"install"`` mints it, ``"remove"`` takes it away.
      * ``name``    – distribution name; defaults to ``brokenlib``.
      * ``version`` – defaults to ``9.9.9``.
      * ``reason``  – the ImportError text; defaults to the DLL-load wording.

    Answers ``{"name", "version", "path", "versionSatisfied", "importError"}``
    so a caller can assert the premise — pip WOULD skip this, and the import
    DOES fail — before asserting anything about a user-facing surface.

    The files are the one disk's, so this process writes them; the folder is
    on every backend process's import path, since whichever process the page
    reaches installs and probes.
    """
    import importlib
    import importlib.util
    import sys

    from utk_curio.backend.app.packages.infrastructure import pip_runner

    body = request.get_json(silent=True) or {}
    action = (body.get("action") or "install").strip()
    name = (body.get("name") or _BROKEN_LIB_NAME).strip()
    version = (body.get("version") or _BROKEN_LIB_VERSION).strip()
    reason = body.get("reason") or _BROKEN_LIB_REASON

    if action not in ("install", "remove"):
        return jsonify({"error": "action must be 'install' or 'remove'"}), 400
    # The name becomes a directory and a module filename, so keep it to the
    # shape a distribution name actually has.
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,40}", name):
        return jsonify({"error": f"invalid name: {name!r}"}), 400
    if not re.fullmatch(r"[0-9][0-9A-Za-z.]{0,20}", version):
        return jsonify({"error": f"invalid version: {version!r}"}), 400

    root = _broken_lib_root()

    if action == "remove":
        # Only what this call names. The API invites naming a distribution, so
        # removing one must not silently take away the others a test staged.
        targets = [root / f"{name}.py", *root.glob(f"{name}-*.dist-info")]
        # Importing the fake leaves compiled bytecode behind, and a stale
        # __pycache__ entry both outlives the source and keeps the directory
        # non-empty, which is how the path stayed on sys.path after a removal.
        targets += list(root.glob(f"__pycache__/{name}.*.pyc"))
        for path in targets:
            if path.is_dir():
                shutil.rmtree(path, ignore_errors=True)
            elif path.is_file():
                path.unlink()
        remaining = sorted(
            p.name for p in root.glob("*") if p.name != "__pycache__"
        ) if root.is_dir() else []
        if not remaining:
            shutil.rmtree(root, ignore_errors=True)
        try:
            every_process.everywhere("broken-library", {"path": str(root), "onPath": bool(remaining)})
        except every_process.NotEveryProcess as exc:
            return _not_every_process(exc)
        return jsonify({"name": name, "removed": True, "remaining": remaining}), 200

    # Checked here rather than beside the other input validation, because it is
    # only true of `install`: by the time a test removes what it staged, the
    # name resolves precisely because this route made it resolve.
    #
    # A name that ALREADY resolves would not be a fake broken library, it would
    # be a real broken one: the module lands in a directory that goes on
    # sys.path[0] and on PYTHONPATH, so `{"name": "json"}` makes every probe
    # child and every pip child this backend spawns die on startup, and the
    # import failures the suite then reports are its own doing.
    if name in sys.stdlib_module_names or importlib.util.find_spec(name) is not None:
        return jsonify({
            "error": f"{name!r} already resolves; staging it would shadow a real "
                     f"module for this backend and every process it spawns",
        }), 400

    info = root / f"{name}-{version}.dist-info"
    info.mkdir(parents=True, exist_ok=True)
    (info / "METADATA").write_text(
        f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n",
        encoding="utf-8",
    )
    (info / "top_level.txt").write_text(f"{name}\n", encoding="utf-8")
    # The module raises rather than being absent, because "absent" is a
    # different bug with a different remedy: pip would reinstall it.
    (root / f"{name}.py").write_text(
        f"raise ImportError({reason!r})\n", encoding="utf-8",
    )

    path = str(root)
    try:
        every_process.everywhere("broken-library", {"path": path, "onPath": True})
    except every_process.NotEveryProcess as exc:
        return _not_every_process(exc)

    return jsonify({
        "name": name,
        "version": version,
        "path": path,
        # The premise, measured rather than asserted: pip is satisfied ...
        "versionSatisfied": pip_runner.is_satisfied(name, ""),
        # ... and the import is not.
        "importError": pip_runner.import_failures([name]).get(name),
    }), 200


@every_process.step("broken-library")
def _broken_library_here(arguments: dict) -> dict:
    """The fake libraries' folder ``path`` on this process's import path and
    its children's (``onPath``), or off both, and its import caches and
    probes forgotten: the metadata finder caches folder listings, and the
    probe keeps its answer per distribution and version, so both would
    otherwise answer from before."""
    import importlib
    import os
    import sys

    from utk_curio.backend.app.packages.infrastructure import pip_runner

    path = str(arguments["path"])
    if arguments.get("onPath"):
        if path not in sys.path:
            sys.path.insert(0, path)
        existing = os.environ.get("PYTHONPATH")
        if not existing or path not in existing.split(os.pathsep):
            os.environ["PYTHONPATH"] = f"{path}{os.pathsep}{existing}" if existing else path
    else:
        _drop_from_import_path(path)
    importlib.invalidate_caches()
    pip_runner.forget_import_probes()
    return {}


def _drop_from_import_path(path: str) -> None:
    """Take *path* back off ``sys.path`` and ``PYTHONPATH``."""
    import os
    import sys

    while path in sys.path:
        sys.path.remove(path)
    existing = os.environ.get("PYTHONPATH")
    if existing:
        # Empty entries are preserved: CPython reads one as the launch cwd, so
        # dropping it would quietly change what every child can import - a
        # side effect of a teardown, felt only by whatever runs next.
        kept = [p for p in existing.split(os.pathsep) if p != path]
        if any(kept):
            os.environ["PYTHONPATH"] = os.pathsep.join(kept)
        else:
            os.environ.pop("PYTHONPATH", None)


#: Saved on the first override so ``normal`` can put them back. Module-level
#: because the override outlives the request that set it — that is the point:
#: the install it has to affect happens in a LATER request.
_PIP_ORIGINALS: dict = {}

#: What each mode makes pip do. The messages are fixed so a test can assert on
#: them without depending on an index, a network or a pip version.
_PIP_MODES = ("normal", "install-error", "spec-error", "probe-error")


@testing_bp.route("/pip-behaviour", methods=["POST"])
def pip_behaviour():
    """Make this backend's pip fail on purpose, deterministically.

    The install seam has three answers, and only one of them can be staged from
    outside the server. "The library installed and does not import" has
    ``/api/testing/broken-library``; "pip itself failed" and "the probe could
    not run" have nothing, because both live in a subprocess the backend spawns
    and neither can be provoked offline — an unreachable index produces a
    different message every time, and on a machine with a warm wheel cache it
    may not fail at all.

    So they are staged here, in the process that owns them, for the same reason
    ``dataset-paths`` and ``package-store`` resolve here: a pytest process (or
    one talking to a container) cannot reach into this one.

    Body: ``{"mode": "normal" | "install-error" | "spec-error" | "probe-error"}``

      * ``install-error`` — ``install_python_deps`` raises ``PipInstallError``,
        the shape of pip exiting non-zero.
      * ``spec-error`` — it raises ``PipSpecError``, the shape of a requirement
        pip's grammar rejects. A different answer from the caller's side (400
        rather than 502), which is the distinction worth holding.
      * ``probe-error`` — both import probes raise, so the diagnostic is the
        thing that is broken. The install must still succeed and must not
        report a clean bill of health it did not earn.
      * ``normal`` — put the real functions back.

    Overriding is idempotent and always restores from the ORIGINALS captured on
    the first call, so repeated or interleaved modes cannot stack wrappers.

    A package is added, and a dataflow's libraries installed, by whichever
    backend process the page reaches, so every process of the start fails the
    same way.
    """
    body = request.get_json(silent=True) or {}
    mode = (body.get("mode") or "normal").strip()
    if mode not in _PIP_MODES:
        return jsonify({"error": f"mode must be one of {list(_PIP_MODES)}"}), 400
    try:
        every_process.everywhere("pip-behaviour", {"mode": mode})
    except every_process.NotEveryProcess as exc:
        return _not_every_process(exc)
    return jsonify({"mode": mode}), 200


@every_process.step("pip-behaviour")
def _pip_behaviour_here(arguments: dict) -> dict:
    """This process's pip made to fail the way ``mode`` names, or put back."""
    from utk_curio.backend.app.packages.infrastructure import pip_runner

    mode = str(arguments.get("mode") or "normal")
    if mode not in _PIP_MODES:
        raise ValueError(f"mode must be one of {list(_PIP_MODES)}")
    if not _PIP_ORIGINALS:
        _PIP_ORIGINALS.update({
            "install_python_deps": pip_runner.install_python_deps,
            "import_failures": pip_runner.import_failures,
            "import_failures_in": pip_runner.import_failures_in,
        })

    for name, original in _PIP_ORIGINALS.items():
        setattr(pip_runner, name, original)

    if mode == "install-error":
        def _fail(deps, on_line=None):
            raise pip_runner.PipInstallError(
                "ERROR: Could not find a version that satisfies the requirement")
        pip_runner.install_python_deps = _fail
    elif mode == "spec-error":
        def _bad_spec(deps, on_line=None):
            raise pip_runner.PipSpecError(
                "'>= 1.26' is not a valid version constraint for 'numpy'")
        pip_runner.install_python_deps = _bad_spec
    elif mode == "probe-error":
        def _no_probe(*a, **kw):
            raise OSError("no subprocesses here")
        pip_runner.import_failures = _no_probe
        pip_runner.import_failures_in = _no_probe

    pip_runner.forget_import_probes()
    return {"mode": mode}


@testing_bp.route("/package-store", methods=["POST"])
def package_store():
    """Read or perturb one file in a user's package store.

    For the #194 delivery regression. A fix can ship inside a package at an
    unchanged version, and the question that test asks is whether an existing
    install picks it up — which means the test has to make a store copy stale
    and then read it back. Neither is possible from the pytest process when the
    stack runs in a container, because it does not share that filesystem. So it
    happens here, in the process that does, for the same reason ``dataset-paths``
    resolves paths here rather than in the harness.

    Body (JSON):
      * ``username`` – required; whose store to act on.
      * ``dirName``  – required; ``<packageId>@<major>``, validated.
      * ``action``   – ``"hash"`` reads, ``"stale"`` perturbs.
      * ``path``     – file inside the package, POSIX-relative.
                       Defaults to ``manifest.json``.

    ``hash`` answers ``{"sha256": "...", "catalog_sha256": "..."}`` so a caller
    can compare the store copy against the catalog it came from in one call.
    ``stale`` appends a marker byte to the file and records the result as the
    copy the catalog installed, then answers the same shape, after which the
    two hashes differ.

    Every action runs under the store lock the seeder swaps under, so a seeding
    pass lands before or after it and the answer describes the copy the action
    left.
    """
    import hashlib

    from utk_curio.backend.app.packages.infrastructure.locks import package_seed_lock
    from utk_curio.backend.app.packages.repositories import seed_state
    from utk_curio.backend.app.packages.repositories.catalog_dir import catalog_root as _catalog_root
    from utk_curio.backend.app.packages.service import (
        PACKAGE_DIR_RE,
        package_dir,
    )
    from utk_curio.backend.app.projects.services import _user_dir_key

    body = request.get_json(silent=True) or {}
    username = (body.get("username") or "").strip()
    dir_name = (body.get("dirName") or "").strip()
    action = (body.get("action") or "hash").strip()
    rel = (body.get("path") or "manifest.json").strip()

    if not username or not dir_name:
        return jsonify({"error": "username and dirName are required"}), 400
    if not PACKAGE_DIR_RE.match(dir_name):
        return jsonify({"error": f"invalid dirName: {dir_name!r}"}), 400
    if action not in ("hash", "stale", "reset"):
        return jsonify({"error": "action must be 'hash', 'stale' or 'reset'"}), 400
    # Narrow the writable surface by hand: this route can only ever touch a
    # file INSIDE one validated package directory.
    if not rel or rel.startswith("/") or ".." in rel.split("/"):
        return jsonify({"error": f"invalid path: {rel!r}"}), 400

    user = user_repo.user_by_identifier(username)
    if user is None:
        return jsonify({"error": f"no such user: {username}"}), 404

    store_key = _user_dir_key(user)
    try:
        store_root = package_dir(store_key, dir_name)
    except Exception as exc:  # noqa: BLE001 — traversal guard etc.
        return jsonify({"error": str(exc)}), 400

    def _sha256(path):
        h = hashlib.sha256()
        h.update(path.read_bytes())
        return h.hexdigest()

    # The lock every other reader and writer of the store holds (memo dev/99).
    # The page's own requests run seeding passes: one landing between the
    # plant's record and its read-back would refresh the planted copy and the
    # plant would answer the catalog's hash, and a read could fall between a
    # swap's two renames.
    with package_seed_lock(store_key):
        if action == "reset":
            # Drop the store copy so the next install is a true first install.
            #
            # A test cannot get this by using a fresh username. The store is keyed
            # by user ID, and the e2e harness truncates the ``user`` table between
            # tests, so SQLite reissues low ids and a brand-new account inherits
            # whatever the last occupant of that id left on disk, including, for
            # this test, a deliberately damaged file. That is the hazard the recheck
            # logged as F6; until it is fixed at the source, a test that needs a
            # known starting state has to say so explicitly.
            import shutil

            if store_root.is_dir():
                shutil.rmtree(store_root, ignore_errors=True)
            seed_state.clear(store_key, dir_name)
            return jsonify({"reset": dir_name, "present": store_root.is_dir()}), 200

        target = store_root / rel
        if not target.is_file():
            return jsonify({"error": f"not in the store: {dir_name}/{rel}"}), 404

        if action == "stale":
            from utk_curio.backend.app.packages.repositories.archive import refresh_package_integrity

            # A marker byte rather than a rewrite: the file stays valid for anything
            # that only parses it, so the ONLY thing this changes is the hash.
            with open(target, "ab") as fh:
                fh.write(b"\n// stale-marker\n")
            # ...and then rewrite the store copy's own integrity.json to match.
            #
            # This is what makes it an UPGRADE rather than a corruption, and the
            # distinction is the whole point. A real upgrade leaves the user's copy
            # internally consistent: its files and its integrity map agree, they
            # are simply an older pair than the catalog's. Perturbing the file alone
            # leaves the store's map still quoting the original hash, so it matches
            # the catalog's map and the refresh correctly declines to act: the copy
            # is damaged, not out of date, and repairing damage is a different job
            # (`_package_is_healthy`). Skipping this step made the first version of
            # this endpoint simulate the wrong thing entirely.
            #
            # ...and record that older pair as the copy the catalog installed,
            # which is what an upgrade leaves behind. Clearing the record instead
            # made the copy look like one from before the record existed, and a
            # copy recorded as the user's own is never refreshed at all (#564).
            integrity = refresh_package_integrity(store_root)
            seed_state.mark_installed(
                store_key, dir_name, catalog_copy=seed_state.copy_digest(integrity),
            )

        catalog_file = _catalog_root() / dir_name / rel
        answer = {
            "sha256": _sha256(target),
            "catalog_sha256": _sha256(catalog_file) if catalog_file.is_file() else None,
            "path": rel,
            "dirName": dir_name,
        }
    return jsonify(answer), 200


#: The pip settings ``wheelhouse`` overrides, with the values they had before
#: the first stage, so ``restore`` puts back exactly what was there: a variable
#: that was unset is removed again, not left empty. Module level, like
#: ``_PIP_ORIGINALS``: the install it has to reach happens in a LATER request.
_WHEELHOUSE_ENV_KEYS = ("PIP_NO_INDEX", "PIP_FIND_LINKS", "PIP_DISABLE_PIP_VERSION_CHECK")
_WHEELHOUSE_ENV_ORIGINALS: dict = {}

#: Staging uninstalls the distributions it stages from the interpreter every
#: sandbox of the stack imports from, so only a test library's name may reach
#: it: ``curio-wheelhouse-<name>``, a name no index carries.
_WHEELHOUSE_DIST_RE = re.compile(r"curio[-_.]wheelhouse[-_.][a-z0-9][a-z0-9_.-]{0,40}", re.IGNORECASE)
_WHEEL_FILE_RE = re.compile(
    r"(?P<dist>[A-Za-z0-9][A-Za-z0-9_.]*)-(?P<version>[0-9][0-9A-Za-z.]*)-py3-none-any\.whl"
)
#: A test wheel is a few hundred bytes.
_WHEEL_MAX_BYTES = 64 * 1024


def _wheelhouse_root():
    """Where the staged wheels live: inside the test rig's state tree."""
    from utk_curio.backend.app.common.user_storage import curio_root

    return curio_root() / "test-wheelhouse"


def _staged_dists() -> list[str]:
    """The distributions of the wheels in the wheelhouse, as their files name them."""
    root = _wheelhouse_root()
    if not root.is_dir():
        return []
    dists = []
    for path in sorted(root.glob("*.whl")):
        match = _WHEEL_FILE_RE.fullmatch(path.name)
        if match:
            dists.append(match.group("dist"))
    return dists


def _installed_map(dists) -> dict:
    """Whether pip's metadata holds each distribution, asked afresh."""
    import importlib

    from utk_curio.backend.app.packages.infrastructure import pip_runner

    # The metadata finder caches directory listings, and pip ran in a child.
    importlib.invalidate_caches()
    pip_runner.forget_import_probes()
    return {dist: pip_runner.is_satisfied(dist, "") for dist in dists}


@testing_bp.route("/wheelhouse", methods=["POST"])
def wheelhouse():
    """Make this backend's pip install from a local wheelhouse, and from nothing else.

    A package declares its libraries, and Curio installs them when the package
    is added, when a dataflow whose lockfile names it is opened, and at launch.
    A test of those installs has to run the real pip and stay offline. pip
    reads both from its environment (``PIP_NO_INDEX`` with ``PIP_FIND_LINKS``,
    as ``test_backend_runtime.py`` sets them), and only this process's
    environment reaches the pip it spawns, so the wheelhouse is staged here,
    for the same reason ``broken-library`` and ``package-store`` act here.

    Body (JSON):
      * ``action`` - ``"stage"``, ``"status"`` or ``"restore"``.
      * ``wheels`` - stage: ``[{"filename", "content"}]``, the content in
        base64, each a ``curio-wheelhouse-*`` distribution.
      * ``names``  - status: the distributions to ask about.

    ``stage`` writes the wheels, points pip at them with no index, and
    uninstalls any copy of their distributions an earlier run left, so the
    install a test then sets off is a real one. ``status`` and ``stage`` answer
    ``installed``, per distribution. ``restore`` puts pip's settings back,
    removes the wheelhouse and uninstalls what it held.

    The wheels and the uninstall are the one disk's and the one interpreter's,
    so this process does them; pip's settings are every backend process's,
    since whichever process the page reaches installs.
    """
    import base64
    import binascii

    from utk_curio.backend.app.packages.infrastructure import pip_runner

    body = request.get_json(silent=True) or {}
    action = (body.get("action") or "").strip()
    if action not in ("stage", "status", "restore"):
        return jsonify({"error": "action must be 'stage', 'status' or 'restore'"}), 400

    if action == "status":
        names = body.get("names")
        if not isinstance(names, list) or not names or not all(
            isinstance(name, str) and _WHEELHOUSE_DIST_RE.fullmatch(name) for name in names
        ):
            return jsonify({"error": "names must list curio-wheelhouse-* distributions"}), 400
        return jsonify({"installed": _installed_map(names)}), 200

    root = _wheelhouse_root()
    if action == "restore":
        staged = _staged_dists()
        # Settings first, in every process: whatever the uninstall below
        # answers, no later pip may be left reading only a wheelhouse.
        try:
            every_process.everywhere("wheelhouse", {"restore": True})
        except every_process.NotEveryProcess as exc:
            return _not_every_process(exc)
        shutil.rmtree(root, ignore_errors=True)
        pip_runner.uninstall_python_deps(staged)
        return jsonify({"restored": True, "installed": _installed_map(staged)}), 200

    wheels = body.get("wheels")
    if not isinstance(wheels, list) or not wheels:
        return jsonify({"error": "wheels must be a non-empty list"}), 400
    decoded: dict[str, bytes] = {}
    for wheel in wheels:
        wheel = wheel if isinstance(wheel, dict) else {}
        filename = str(wheel.get("filename") or "")
        match = _WHEEL_FILE_RE.fullmatch(filename)
        if not match or not _WHEELHOUSE_DIST_RE.fullmatch(match.group("dist")):
            return jsonify({"error": f"not a curio-wheelhouse-* wheel: {filename!r}"}), 400
        try:
            data = base64.b64decode(str(wheel.get("content") or ""), validate=True)
        except (binascii.Error, ValueError):
            return jsonify({"error": f"{filename}: the content is not base64"}), 400
        if not data or len(data) > _WHEEL_MAX_BYTES:
            return jsonify({"error": f"{filename}: {len(data)} bytes is not a test wheel"}), 400
        decoded[filename] = data

    shutil.rmtree(root, ignore_errors=True)
    root.mkdir(parents=True)
    for filename, data in decoded.items():
        (root / filename).write_bytes(data)
    dists = _staged_dists()
    # A copy an earlier run left would make pip answer "already satisfied", and
    # a test would pass over an install that never ran.
    pip_runner.uninstall_python_deps(dists)
    try:
        every_process.everywhere("wheelhouse", {"root": str(root)})
    except every_process.NotEveryProcess as exc:
        return _not_every_process(exc)
    return jsonify({
        "wheelhouse": str(root),
        "wheels": sorted(decoded),
        "installed": _installed_map(dists),
    }), 200


@every_process.step("wheelhouse")
def _wheelhouse_here(arguments: dict) -> dict:
    """This process's pip pointed at the wheelhouse ``root`` with no index,
    or with ``restore`` put back as it was before the first, and its import
    probes forgotten: the next install it runs reads what is there now."""
    import importlib
    import os

    from utk_curio.backend.app.packages.infrastructure import pip_runner

    if arguments.get("restore"):
        for key, value in _WHEELHOUSE_ENV_ORIGINALS.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        _WHEELHOUSE_ENV_ORIGINALS.clear()
    else:
        if not _WHEELHOUSE_ENV_ORIGINALS:
            _WHEELHOUSE_ENV_ORIGINALS.update({key: os.environ.get(key) for key in _WHEELHOUSE_ENV_KEYS})
        os.environ["PIP_NO_INDEX"] = "1"
        os.environ["PIP_FIND_LINKS"] = str(arguments["root"])
        os.environ["PIP_DISABLE_PIP_VERSION_CHECK"] = "1"
    importlib.invalidate_caches()
    pip_runner.forget_import_probes()
    return {}


#: Only a test package may be planted in the shared catalog or removed from it
#: through here, so no test can replace or delete a package Curio ships.
_TEST_PACKAGE_DIR_RE = re.compile(r"test\.[a-z][a-z0-9-]{0,62}@(?:0|[1-9][0-9]{0,3})")
#: A test package is a manifest and a starter or two.
_TEST_PACKAGE_MAX_FILES = 16
_TEST_PACKAGE_MAX_BYTES = 256 * 1024


@testing_bp.route("/catalog-package", methods=["POST"])
def catalog_package():
    """Put a test package in this backend's shared catalog, or take it out.

    Adding a package copies it from the shared catalog (``catalog_root()``)
    into the user's store and installs the libraries its manifest declares. A
    test of that install needs a package only the test has, in the catalog, and
    not yet in the user's store: a store copy is answered as already added and
    installs nothing. The catalog is in the stack's own filesystem, which a
    pytest process talking to a container cannot write, so it is written here.
    Each e2e shard has its own catalog (``tests/shards.py``).

    Body (JSON):
      * ``action``      - ``"plant"`` or ``"remove"``.
      * ``dirName``     - ``test.<name>@<major>``; nothing else passes.
      * ``files``       - plant: ``{relative path: text}``, with ``manifest.json``.
      * ``binaryFiles`` - plant, optional: ``{relative path: base64}`` under
        ``models/``, a test model package's weights.

    ``plant`` replaces any earlier copy and writes its ``integrity.json``;
    ``remove`` deletes the folder. Neither touches a user's store.
    """
    import base64 as _base64
    import binascii as _binascii
    import json as _json

    from utk_curio.backend.app.packages.repositories.archive import refresh_package_integrity
    from utk_curio.backend.app.packages.repositories.catalog_dir import catalog_root as _catalog_root

    body = request.get_json(silent=True) or {}
    action = (body.get("action") or "").strip()
    dir_name = (body.get("dirName") or "").strip()
    if action not in ("plant", "remove"):
        return jsonify({"error": "action must be 'plant' or 'remove'"}), 400
    if not _TEST_PACKAGE_DIR_RE.fullmatch(dir_name):
        return jsonify({"error": f"not a test package: {dir_name!r}"}), 400

    target = _catalog_root() / dir_name
    if action == "remove":
        shutil.rmtree(target, ignore_errors=True)
        return jsonify({"removed": dir_name, "present": target.exists()}), 200

    def _safe(rel) -> bool:
        return (isinstance(rel, str) and bool(rel) and not rel.startswith("/") and "\\" not in rel
                and ".." not in rel.split("/") and rel != "integrity.json")

    files = body.get("files")
    if not isinstance(files, dict) or "manifest.json" not in files:
        return jsonify({"error": "files must map relative paths to text, with manifest.json"}), 400
    binary_files = body.get("binaryFiles") or {}
    if not isinstance(binary_files, dict):
        return jsonify({"error": "binaryFiles must map paths under models/ to base64"}), 400
    weights: dict[str, bytes] = {}
    for rel, encoded in binary_files.items():
        if not _safe(rel) or not rel.startswith("models/") or rel in files or not isinstance(encoded, str):
            return jsonify({"error": f"invalid weights file: {rel!r}"}), 400
        try:
            weights[rel] = _base64.b64decode(encoded, validate=True)
        except (_binascii.Error, ValueError):
            return jsonify({"error": f"{rel!r} is not base64"}), 400
    size = sum(len(str(t)) for t in files.values()) + sum(len(b) for b in weights.values())
    if len(files) + len(weights) > _TEST_PACKAGE_MAX_FILES or size > _TEST_PACKAGE_MAX_BYTES:
        return jsonify({"error": "a test package is a manifest and a few small files"}), 400
    for rel, text in files.items():
        if not _safe(rel) or not isinstance(text, str):
            return jsonify({"error": f"invalid file: {rel!r}"}), 400
    try:
        manifest = _json.loads(files["manifest.json"])
    except ValueError:
        return jsonify({"error": "manifest.json is not JSON"}), 400
    declared = f"{manifest.get('id')}@{(manifest.get('compatibility') or {}).get('major')}"
    if declared != dir_name:
        return jsonify({"error": f"manifest.json declares {declared}, not {dir_name}"}), 400

    shutil.rmtree(target, ignore_errors=True)
    for rel, text in files.items():
        path = target / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    for rel, data in weights.items():
        path = target / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    refresh_package_integrity(target)
    return jsonify({"planted": dir_name, "files": sorted([*files, *weights])}), 200


#: The most a stand-in's files may weigh in all: a tiny model, never real weights.
_STAND_IN_MAX_BYTES = 128 * 1024 * 1024
#: The record a plant keeps in the entry folder, or in the package's own for a
#: plant of sources alone, of what it wrote in the package, and of the package's
#: own text of each source it wrote another of, so a removal takes that alone. A
#: dotfile, which the package's integrity and archives leave out, as they leave
#: out the stamps.
_PLANTED_RECORD = ".curio-test-planted.json"


def _is_relative(rel: object) -> bool:
    return (isinstance(rel, str) and bool(rel) and not rel.startswith("/") and "\\" not in rel
            and ".." not in rel.split("/"))


def _is_as_planted(folder, rel: str, digest: str) -> bool:
    import hashlib

    target = folder / rel
    return (_is_relative(rel) and target.is_file() and not target.is_symlink()
            and hashlib.sha256(target.read_bytes()).hexdigest() == digest)


def _sources_refusal(root, dir_name: str, sources) -> str | None:
    """Why *sources* cannot be planted in the package *dir_name*, in *root*, or
    None: each is a text for a file the package has under ``sources/``."""
    if not isinstance(sources, dict):
        return "sources must map paths under sources/ to text"
    for rel, source in sources.items():
        if not (_is_relative(rel) and rel.startswith("sources/") and (root / rel).is_file() and isinstance(source, str)):
            return f"{rel!r} is no text for a file {dir_name} has under sources/"
    return None


def _record_of_sources(root, sources: dict[str, str]) -> dict:
    """What a plant's record keeps of the *sources* it writes: the digest of
    each, with the package's own text and its own integrity."""
    import hashlib

    return {
        "sources": {
            rel: {"planted": hashlib.sha256(source.encode("utf-8")).hexdigest(),
                  "own": (root / rel).read_bytes().decode("utf-8")}
            for rel, source in sources.items()
        },
        "integrity": (root / "integrity.json").read_bytes().decode("utf-8"),
    }


def _write_sources(root, sources: dict[str, str]) -> None:
    """Each of *sources* in the package in *root*, and its integrity after them."""
    from utk_curio.backend.app.packages.repositories.archive import refresh_package_integrity

    for rel, source in sources.items():
        (root / rel).write_bytes(source.encode("utf-8"))
    if sources:
        refresh_package_integrity(root)


def _remove_planted(root, entry) -> list[str]:
    """Take out what a plant put in the catalog package in *root*, by the record
    in its entry folder *entry*, or in *root* for a plant of sources alone: each file still as planted, with its stamp,
    and each source still as planted, for which the package's own text comes
    back, with its own ``integrity.json``; then the record, then each folder
    the plant made, once it is empty. A file or a source that is no longer as
    planted, such as a file a download put in its place, stays. The files
    removed, by their path in the entry."""
    import json as _json

    from utk_curio.backend.app.packages.domain import model_fetch

    record_path = entry / _PLANTED_RECORD
    try:
        record = _json.loads(record_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    removed = [rel for rel, digest in sorted((record.get("files") or {}).items()) if _is_as_planted(entry, rel, digest)]
    for rel in removed:
        model_fetch.discard(entry / rel)
    sources = record.get("sources") or {}
    planted = [rel for rel, source in sources.items() if _is_as_planted(root, rel, source["planted"])]
    for rel in planted:
        (root / rel).write_bytes(sources[rel]["own"].encode("utf-8"))
    if planted:
        (root / "integrity.json").write_bytes(record["integrity"].encode("utf-8"))
    record_path.unlink(missing_ok=True)
    for rel in record.get("folders") or []:
        if _is_relative(rel):
            with contextlib.suppress(OSError):
                (root / rel).rmdir()
    return removed


def _package_digest(root) -> str:
    """One digest of the package in *root*: of its files, each read, and of its
    ``integrity.json``. The same before a plant and after its removal, it says
    that the removal put the package back."""
    import hashlib
    import json as _json

    from utk_curio.backend.app.packages.repositories.archive import _build_integrity

    held = [_build_integrity(root), (root / "integrity.json").read_text(encoding="utf-8")]
    return hashlib.sha256(_json.dumps(held).encode("utf-8")).hexdigest()


@testing_bp.route("/fetched-weights", methods=["POST"])
def fetched_weights():
    """Plant a stand-in for the weights a catalog model package's ``fetch``
    names, or take it out.

    No CI run holds such weights (SAM 3's are Meta's 3.4 GB) and no test may
    open a socket to download them, so a test of a dataflow that runs such a
    model plants a stand-in, a tiny model with random weights
    (``tests/_support/tiny_sam3.py``) or the model's recorded answers
    (``tests/_support/tile2net_answers/``), in the catalog's copy of the
    package, laid out as ``scripts/fetch_model_weights.py`` leaves the real
    ones: each file the block lists in its entry folder, readable by every
    account, and stamped with the digest the block names
    (``model_fetch.write_stamp``), the stamp being what Curio reads to tell
    they are in place (``model_fetch.is_stamped``). Where the package's code
    checks its weights, or could not read a stand-in for them, the plant writes
    another text of that source too, and the package's ``integrity.json``
    after it: an account's copy of the package follows the catalog's. A node
    then runs on the stand-in, and the Model Catalog says the weights need no
    download. The catalog is in the stack's own filesystem, which a pytest
    process talking to a container cannot write, so it is written here.

    Body (JSON):
      * ``action``  - ``"plant"`` or ``"remove"``.
      * ``dirName`` - a package of the catalog whose model block has a ``fetch``.
      * ``files``   - plant: ``{path in the entry: base64}``, every file the
        ``fetch`` lists and no other.
      * ``sources`` - plant, optional: ``{path in the package: text}``, files
        the package has under ``sources/``.

    A plant is refused (409) where ``--model-weights-dir`` names the folder of
    the weights, which stacks share, and where a file the block lists, or its
    stamp, is already in the entry folder: real weights, or a download's,
    which no plant replaces. It keeps a record of what it wrote, with the
    package's own texts, before it writes any of it, and a ``remove`` takes out
    that alone (:func:`_remove_planted`); a plant of a package already planted
    takes the earlier plant out first. A ``remove`` answers ``package`` too, a
    digest of the package with no plant in it (:func:`_package_digest`).
    """
    import base64 as _base64
    import binascii as _binascii
    import hashlib
    import json as _json
    import os

    from utk_curio.backend.app.packages.domain import model_fetch
    from utk_curio.backend.app.packages.domain.manifest import ManifestError
    from utk_curio.backend.app.packages.domain.package_id import PACKAGE_DIR_RE
    from utk_curio.backend.app.packages.repositories.catalog_dir import catalog_root as _catalog_root
    from utk_curio.backend.app.packages.repositories.catalog_dir import model_weights_dir
    from utk_curio.backend.app.packages.repositories.manifests import load_package_manifest

    body = request.get_json(silent=True) or {}
    action = (body.get("action") or "").strip()
    dir_name = (body.get("dirName") or "").strip()
    if action not in ("plant", "remove"):
        return jsonify({"error": "action must be 'plant' or 'remove'"}), 400
    if not PACKAGE_DIR_RE.match(dir_name):
        return jsonify({"error": f"not a package: {dir_name!r}"}), 400
    root = _catalog_root() / dir_name
    try:
        manifest = load_package_manifest(root)
    except (ManifestError, OSError, ValueError):
        return jsonify({"error": f"the catalog has no package {dir_name}"}), 404
    block = manifest.model
    if manifest.kind != "model" or block is None or block.fetch is None:
        return jsonify({"error": f"{dir_name} is not a model package whose weights a fetch names"}), 400
    entry = root / block.entry
    if action == "remove":
        removed = _remove_planted(root, entry)
        return jsonify({"removed": removed, "dirName": dir_name, "package": _package_digest(root)}), 200

    if model_weights_dir() is not None:
        return jsonify({
            "error": "--model-weights-dir names the folder of the weights, which stacks share: no stand-in is planted there",
        }), 409
    listed = {item.path: item for item in block.fetch.files}
    files = body.get("files")
    if not isinstance(files, dict) or set(files) != set(listed):
        return jsonify({"error": f"files must be every file the fetch lists and no other: {sorted(listed)}"}), 400
    planted: dict[str, bytes] = {}
    for rel, encoded in files.items():
        if not isinstance(encoded, str):
            return jsonify({"error": f"{rel!r} is not base64"}), 400
        try:
            planted[rel] = _base64.b64decode(encoded, validate=True)
        except (_binascii.Error, ValueError):
            return jsonify({"error": f"{rel!r} is not base64"}), 400
    if sum(len(data) for data in planted.values()) > _STAND_IN_MAX_BYTES:
        return jsonify({"error": "a stand-in is a tiny model, a few files of a few megabytes"}), 400
    sources = body.get("sources") or {}
    if (refusal := _sources_refusal(root, dir_name, sources)) is not None:
        return jsonify({"error": refusal}), 400

    _remove_planted(root, entry)
    in_place = sorted(
        rel for rel in listed
        if os.path.lexists(entry / rel) or os.path.lexists(model_fetch.stamp_path(entry / rel))
    )
    if in_place:
        return jsonify({"error": f"the weights of {dir_name} are in place ({', '.join(in_place)}): no stand-in replaces them"}), 409

    made: list[str] = []
    for rel in listed:
        folder = (entry / rel).parent
        missing = []
        while folder != root and not folder.exists():
            missing.append(folder)
            folder = folder.parent
        for new in reversed(missing):
            new.mkdir()
            os.chmod(new, model_fetch.FOLDER_MODE)
            made.append(new.relative_to(root).as_posix())
    record = {
        "files": {rel: hashlib.sha256(data).hexdigest() for rel, data in planted.items()},
        # The deepest first, so each is empty when its turn to go comes.
        "folders": sorted(made, key=lambda rel: rel.count("/"), reverse=True),
        **_record_of_sources(root, sources),
    }
    (entry / _PLANTED_RECORD).write_text(_json.dumps(record, indent=2), encoding="utf-8")
    for rel, data in planted.items():
        target = entry / rel
        target.write_bytes(data)
        os.chmod(target, model_fetch.FILE_MODE)
        model_fetch.write_stamp(target, listed[rel])
    _write_sources(root, sources)
    return jsonify({"planted": dir_name, "files": sorted(listed)}), 200


@testing_bp.route("/package-sources", methods=["POST"])
def package_sources():
    """Plant other texts of a catalog node package's sources, or take them out.

    What a node computes can differ from machine to machine and be as good on
    each, as what View Field's training learns, so no saved picture can hold
    what a dataflow shows after it. A test then plants the package's module that
    computes it with one recorded result in its place
    (``tests/_support/view_field_training/``), in the catalog's copy of the
    package: an account's copy follows the catalog's. The plant writes the
    package's ``integrity.json`` after the texts, keeps a record with the
    package's own, and a ``remove`` puts those back, as those of
    ``/fetched-weights`` do. A package whose weights a ``fetch`` names is that
    route's.

    Body (JSON):
      * ``action``  - ``"plant"`` or ``"remove"``.
      * ``dirName`` - a package of the catalog.
      * ``sources`` - plant: ``{path in the package: text}``, files the package
        has under ``sources/``.

    A ``remove`` answers ``package``, a digest of the package with no plant in
    it (:func:`_package_digest`).
    """
    import json as _json

    from utk_curio.backend.app.packages.domain.manifest import ManifestError
    from utk_curio.backend.app.packages.domain.package_id import PACKAGE_DIR_RE
    from utk_curio.backend.app.packages.repositories.catalog_dir import catalog_root as _catalog_root
    from utk_curio.backend.app.packages.repositories.manifests import load_package_manifest

    body = request.get_json(silent=True) or {}
    action = (body.get("action") or "").strip()
    dir_name = (body.get("dirName") or "").strip()
    if action not in ("plant", "remove"):
        return jsonify({"error": "action must be 'plant' or 'remove'"}), 400
    if not PACKAGE_DIR_RE.match(dir_name):
        return jsonify({"error": f"not a package: {dir_name!r}"}), 400
    root = _catalog_root() / dir_name
    try:
        manifest = load_package_manifest(root)
    except (ManifestError, OSError, ValueError):
        return jsonify({"error": f"the catalog has no package {dir_name}"}), 404
    if manifest.model is not None and manifest.model.fetch is not None:
        return jsonify({"error": f"the weights of {dir_name} are fetched: plant them, and its sources, by fetched-weights"}), 400
    if action == "remove":
        _remove_planted(root, root)
        return jsonify({"dirName": dir_name, "package": _package_digest(root)}), 200

    sources = body.get("sources")
    if (refusal := _sources_refusal(root, dir_name, sources)) is not None or not sources:
        return jsonify({"error": refusal or "sources must hold a text or more"}), 400
    _remove_planted(root, root)
    (root / _PLANTED_RECORD).write_text(_json.dumps(_record_of_sources(root, sources), indent=2), encoding="utf-8")
    _write_sources(root, sources)
    return jsonify({"planted": dir_name, "sources": sorted(sources)}), 200


@testing_bp.route("/source-tiles", methods=["POST"])
def map_tiles_of_a_photo():
    """Put map tiles of a photo where a run finds those Curio has downloaded, or
    take them out.

    A node's run downloads the tiles its code asks ``curio_load_tiles`` for,
    each once for every account (``discovery/infrastructure/tile_store.py``),
    and one that is there is not asked for again. No test asks a photo's
    service, so a test of a dataflow whose node reads a photo puts its tiles
    there first. They are in the stack's own filesystem, which a pytest process
    talking to a container cannot write, so they are written here.

    Body (JSON):
      * ``action``   - ``"plant"`` or ``"remove"``.
      * ``source``   - the photo's source, by its folder in ``discovery/``.
      * ``resource`` - the photo, by its id in that source.
      * ``tiles``    - plant: ``{tile id: base64}``, each tile's picture;
        remove: the ids.

    Both first delete what is there of those tiles, so a run reads the pictures
    a plant sent, and after a removal it finds none of them. ``there`` says how
    many of them are there in the end.
    """
    import base64 as _base64

    from utk_curio.backend.app.discovery.application.catalog import DiscoveryCatalog
    from utk_curio.backend.app.discovery.domain.errors import SourceNotFound
    from utk_curio.backend.app.discovery.domain.request_form import request_digest
    from utk_curio.backend.app.discovery.infrastructure import tile_store
    from utk_curio.backend.app.discovery.providers.request import NoTile, check_tile
    from utk_curio.common.tile_grid import tile_of_id

    body = request.get_json(silent=True) or {}
    action, asked = body.get("action"), body.get("tiles")
    if action not in ("plant", "remove"):
        return jsonify({"error": "action must be 'plant' or 'remove'"}), 400
    if not isinstance(asked, dict if action == "plant" else list) or not asked:
        return jsonify({"error": "tiles must map tile ids to base64, or list the ids to remove"}), 400
    try:
        manifest = DiscoveryCatalog().get_manifest(str(body.get("source")))
    except SourceNotFound as unknown:
        return jsonify({"error": str(unknown)}), 404
    photo = manifest.resource(body.get("resource"))
    if photo is None or photo.request is None:
        return jsonify({"error": f"{manifest.dir_name} has no photo of map tiles {body.get('resource')!r}"}), 400
    tiles, pictures = [], {}
    for tile_id in asked:
        try:
            tile = tile_of_id(tile_id)
            if not photo.request.tile.offers(tile):
                raise ValueError(f"{manifest.name} has no such tile")
            if action == "plant":
                picture = _base64.b64decode(asked[tile_id], validate=True)
                pictures[tile] = picture, check_tile(picture, size=photo.request.tile.size, source=manifest.name)
        except (TypeError, ValueError, NoTile) as wrong:
            return jsonify({"error": f"tile {tile_id!r}: {wrong}"}), 400
        tiles.append(tile)

    digest = request_digest(manifest.provider.base_url, photo.request)
    for tile in tiles:
        while (path := tile_store.file_of(digest, tile)) is not None:
            path.unlink()
    for tile, (picture, ext) in pictures.items():
        tile_store.keep(digest, tile, picture, ext)
    return jsonify({"there": len(tile_store.held(digest, tiles))}), 200
