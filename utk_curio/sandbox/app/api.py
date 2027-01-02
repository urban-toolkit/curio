from flask import request, abort, jsonify, Response
from functools import wraps
import re
import sys
from utk_curio.common import open_files, server_runs
from utk_curio.sandbox import metrics, run_place
from utk_curio.sandbox.app import app
from utk_curio.sandbox.app.auth import require_sandbox_token
from utk_curio.sandbox.isolation import lifecycle
import os

from utk_curio.sandbox.app.worker import _worker_init, execute_code, execute_js_code, execute_tool, chdir_locked
from utk_curio.sandbox.util import package_modules as package_modules_util
from utk_curio.sandbox.util.catalog_helpers import dataset_refs
from utk_curio.sandbox.util.collections import shape_collections, tile_refs
from utk_curio.sandbox.util.input_names import parse_slots
from utk_curio.sandbox.util.secrets import shape_secrets
from utk_curio.sandbox.util.db import connection_in_use

# The log lines below go to sys.__stderr__, the process's own stderr. While a
# node runs in process, sys.stderr is that node's captured stderr for every
# thread (worker.py), so a line printed there by another request showed up in
# the node's output (#770).


def holds_duckdb(view):
    """Keep the shared DuckDB connection open for one whole request.

    Every execution path releases the connection when it finishes, because
    DuckDB allows a single cross-process writer and the backend needs to open
    the file read-only between runs. On a threaded server that release lands
    while other requests are still using the connection: concurrent Autark
    data loads failed mid-INSERT with "Connection already closed!" at ten
    simultaneous users. Under this decorator the release is deferred to
    whichever request leaves last, so the cross-process contract is unchanged
    and no request loses its connection halfway through.

    Note what this is not: a lock. Requests still run in parallel -- N Node
    subprocesses for N Autark loads, exactly as before.
    """
    @wraps(view)
    def wrapper(*args, **kwargs):
        with connection_in_use():
            return view(*args, **kwargs)

    return wrapper
from utk_curio.sandbox.util.codec import (
    PARQUET_ROW_GROUP_ROWS,
    is_geospatial_frame,
    stored_index_levels,
)
from utk_curio.sandbox.util.parsers import (
    arrow_frame_schema,
    arrow_page_batch,
    arrow_page_schema,
    describe_session_artifacts,
    forget_session_artifacts,
    load_artifact,
    only,
    open_tabular_arrow_from_duckdb,
    parseOutput,
    saved_output_kind,
    shape_saved_paths,
    stored_table_levels,
    without_rows,
)
from utk_curio.sandbox import reads as _own_reads
from utk_curio.sandbox.reads import geo_open
from utk_curio.sandbox.reads.geo_open import ReadInAChild
from utk_curio.sandbox.util import envelopes, own_files


def _saved_paths_of_read(art_id):
    """The saved output a read names, as :func:`load_artifact` takes it: the
    file its owner's store holds (``savedPath``), which only the backend
    sends, after checking the name is that dataflow's saved output."""
    saved_path = request.args.get('savedPath') or None
    return {art_id: {"path": saved_path}} if saved_path else None


def _read_session():
    """The session a read is made under: the one the backend names in its
    header (``kept_sessions.SESSION_HEADER``), never in the URL, which a
    request line and a log line hold; else the ``sessionId`` a caller of
    its own names in the query. None for a read under no session. Nothing
    a read prints or answers names it."""
    from utk_curio.common.kept_sessions import SESSION_HEADER

    return request.headers.get(SESSION_HEADER) or request.args.get('sessionId') or None

ARROW_IPC_MIME = "application/vnd.apache.arrow.stream"

# Every header the Arrow artifact response can carry. These are what the JSON
# body carries inline -- kind, dtypes, row counts, which columns are
# JSON-encoded, which are index levels -- so a client that cannot read them
# gets bytes it cannot interpret. The canvas is cross-origin, which means the
# backend has to list them in Access-Control-Expose-Headers; a test pins that
# it lists all of these, so adding one here without adding it there fails
# rather than silently going unreadable in the browser.
ARROW_RESPONSE_HEADERS = (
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
)

# Pre-load heavy libraries once at sandbox startup so every /exec call is fast.
_worker_init()

# No CORS headers here on purpose. The sandbox is reached only by the backend
# over server-to-server HTTP; no browser ever calls it directly (see
# docs/ARCHITECTURE.md). The previous `Access-Control-Allow-Origin: *` granted
# every page in the user's browser permission to read responses from a service
# whose whole job is executing code, for no functional gain.

@app.route('/')
def root():
    abort(403)

@app.route('/live', methods=['GET'])
def live():
    return 'Sandbox is live.'

_resolved_isolation_label = None


def _isolation_label():
    """The isolation mode actually in force, as one word, cached.

    The *resolved* mode, never the requested one: `auto` resolves to `off`, and
    a `fork` that the platform cannot support degrades to `off` on a local
    launch. Reporting `CURIO_ISOLATION` instead would tell an operator what was
    asked for rather than what they got, which is the opposite of useful.

    Cached because the badge asks on every page load and resolution probes the
    platform's capabilities.
    """
    global _resolved_isolation_label
    if _resolved_isolation_label is not None:
        return _resolved_isolation_label

    from utk_curio.sandbox.isolation import mode as isolation_mode
    try:
        resolved, _reason = isolation_mode.resolve_from_environment()
        _resolved_isolation_label = resolved
    except isolation_mode.IsolationUnavailable:
        # A hosted instance in this state never finishes booting (server.py
        # raises), so reaching here means a local launch asked for something
        # unavailable, or a hosted sandbox started past that check, whose
        # runs /exec refuses. Say so rather than implying either mode.
        _resolved_isolation_label = 'unavailable'
    return _resolved_isolation_label


def _isolation_active_label():
    """What node execution is actually DOING, not what was resolved.

    ``_isolation_label`` answers "what did this instance resolve to". That is a
    configuration question and it is settled before any node runs, which makes
    it the wrong thing to check when the question is "did this workload go
    through the confined path".

    The two can disagree, and nothing used to report it. The zygote is started
    lazily, on the first ``/exec`` (``_isolated_runner`` below), and a later
    run that finds it exited starts it again
    (``_restart_the_zygote_if_it_died``); ``server.py`` hardens and lays out
    the container's cgroups at boot but starts no zygote. On a local launch a
    first spawn that fails is not fatal by design - the node still has to run -
    so the sandbox degrades to in-process and caches that for the life of the
    process, while the resolved label goes on saying ``fork``. A hosted
    instance refuses the run instead, and its next run tries the start again,
    so it says ``pending`` until a start succeeds.

    - ``pending``: no node has executed yet, so there is nothing to report.
    - ``fork``: executions are being dispatched to the zygote.
    - ``off``: node code is running in this process.

    Deliberately reports the decision rather than ``lifecycle.is_running()``.
    Liveness answers "is a zygote up right now", which flaps: the zygote can
    die after a workload finishes and be respawned on the next request, and
    neither changes the fact that the executions went through the fork path.
    """
    state = _isolation_state
    if state is None:
        return 'pending'
    return 'fork' if state else 'off'


def _memory_limit():
    """The memory limit isolated nodes run under, as ``(kind, why not a
    cgroup)``: ``cgroup``, ``address space`` with its reason in words from a
    closed list (``node_cgroups.REASONS``), or ``none`` where nodes run in
    this process.

    Before the first isolated run it is the outcome of the layout the
    sandbox made as it started (``lifecycle.memory_limit``), so a deploy
    checks at once what its nodes get.
    """
    if _isolation_label() != 'fork':
        return 'none', None
    from utk_curio.sandbox.isolation import node_cgroups

    kind, reason = lifecycle.memory_limit()
    return kind, node_cgroups.REASONS.get(reason) if reason else None


@app.route('/version', methods=['GET'])
def version():
    from utk_curio import __version__
    # Deliberately un-gated, like /live and /health: this is what the UI's
    # version badge reads through the backend, and it discloses nothing a
    # caller could not learn by watching whether node code can open a socket.
    return jsonify({
        'version': __version__,
        'isolation': _isolation_label(),
        'isolation_active': _isolation_active_label(),
        'memory_limit': _memory_limit()[0],
    })

@app.route('/monitor', methods=['GET'])
@require_sandbox_token
def monitor():
    """Execution counters, live capacity and recent failures, for the backend.

    Gated, unlike /version. /version discloses nothing; this route reports how
    much capacity is free and carries raw failure text, and its only caller is
    the backend, which already holds the shared secret. Nothing else should be
    able to read it directly.

    The isolation labels come from the same two helpers the version badge uses,
    so the badge and the monitor page can never disagree about what this
    sandbox is doing.
    """
    from utk_curio.sandbox.isolation import runner

    payload = metrics.snapshot()
    payload['isolation'] = _isolation_label()
    payload['isolation_active'] = _isolation_active_label()
    payload['memory_limit'], payload['memory_limit_reason'] = _memory_limit()
    payload['errors'] = metrics.errors()

    # The limits actually in force when a zygote is up, else the ones this
    # process would use if one started. Both are worth reporting: an operator
    # comparing a configured budget against a running one is exactly how the
    # "I set --exec-memory-mb and nothing changed" question gets answered.
    config = None
    state = _isolation_state
    if isinstance(state, tuple):
        config = state[1]
    else:
        try:
            config = runner.IsolationConfig.from_environment()
        except Exception:  # noqa: BLE001 - a monitor never fails over config
            config = None

    if config is not None:
        payload['parallelism'] = config.parallelism
        payload['memory_limit_mb'] = config.limits.get('memory_mb')
        payload['cpu_seconds_limit'] = config.limits.get('cpu_seconds')
        payload['wall_timeout_seconds'] = config.wall_timeout
    else:
        payload['parallelism'] = None
        payload['memory_limit_mb'] = None
        payload['cpu_seconds_limit'] = None
        payload['wall_timeout_seconds'] = None

    try:
        payload['zygote_running'] = bool(lifecycle.is_running())
    except Exception:  # noqa: BLE001
        payload['zygote_running'] = None

    # This process's own resident memory. It is the one running node code, so
    # it is the number an operator chasing an OOM actually wants.
    payload['rss_bytes'] = metrics.process_rss_bytes()

    # This process's open files and its soft limit on them (None where
    # unknown), which the backend samples every hour
    # (backend/app/monitor/open_files.py).
    payload['open_files'], payload['open_files_limit'] = open_files.in_use()

    # Contention on the process-wide execution lock, per call site. A slot
    # queue and a lock queue look identical from the outside -- both are a
    # request taking minutes that takes a second when idle -- and only this
    # tells them apart. Cumulative since startup; a caller comparing two
    # snapshots gets the interval.
    try:
        from utk_curio.sandbox.app.worker import _exec_lock

        payload['exec_lock'] = _exec_lock.snapshot()
    except Exception:  # noqa: BLE001 - a monitor never fails over its subject
        payload['exec_lock'] = None

    return jsonify(payload)


@app.route('/get', methods=['GET'])
@require_sandbox_token
@holds_duckdb
def get_artifact():
    """A stored value's envelope, as JSON, or its table as Arrow.

    A value that holds a raster, a bundle or a geo table, and the JSON of a
    node's list or dict, is read in a process of its own when this
    sandbox's isolation is on (``reads/geo_open.py``), and its envelope is
    the one that read writes (:func:`_envelope_read_in_a_child`). A hosted
    instance whose isolated runner cannot start answers 503
    ``runner-unavailable`` instead, as does any sandbox whose zygote exited
    and cannot start again.

    With ``maxRows``, a preview: each table in the value, on its own or in a
    dict, a list or a tuple, at any depth, is its first ``maxRows`` rows, read
    no further, and its own envelope says so (``preview``, ``previewRows`` and
    ``totalRows``). What is no table goes whole. With ``withoutRows``, each
    table inside a dict or a list is its columns alone
    (:func:`~utk_curio.sandbox.util.parsers.without_rows`). With ``only``, names
    with a comma between, a dict is what it holds under them
    (:func:`~utk_curio.sandbox.util.parsers.only`).
    """
    import traceback as _tb

    from utk_curio.sandbox import reads

    art_id = request.args.get('fileName')
    if not art_id:
        abort(400, "fileName is required")
    session_id = _read_session()
    max_rows_param = request.args.get('maxRows')

    if request.accept_mimetypes.best == ARROW_IPC_MIME:
        return _get_artifact_arrow(
            art_id, session_id, max_rows_param,
            allow_geometry=(
                request.headers.get('X-Curio-Accept-Geometry', '').lower() == 'wkb'
            ),
        )

    max_rows = int(max_rows_param) if max_rows_param is not None else None
    try:
        try:
            data = _envelope_here(art_id, session_id, max_rows)
        except ReadInAChild:
            isolation = _read_isolation()
            if isolation is not None:
                return _envelope_read_in_a_child(art_id, session_id, isolation, max_rows)
            # A local launch whose zygote could not be started reads in its
            # own process, as it runs nodes there.
            data = _envelope_here(art_id, session_id, max_rows)
    except reads.ReadRefused as refused:
        # A hosted instance whose isolated runner cannot start refuses the
        # read, as does any sandbox whose zygote exited and cannot start
        # again (_read_isolation), with its status and why, and so is a
        # dict or list output whose JSON holds more than this sandbox reads
        # or cannot be decompressed (parsers._held_json).
        return jsonify({
            'error': refused.code,
            'message': str(refused),
            'fileName': art_id,
        }), refused.status
    except Exception as e:
        # Surface the underlying exception in the response body so callers
        # see *why* the load failed instead of an empty 500 page.
        #
        # ...and in the log as well. The backend does not relay this body (it
        # answers "Error loading artifact: 500 Server Error"), so a load that
        # fails under load left no account of itself anywhere a CI run could
        # read afterwards.
        print(f"[sandbox /get] failed  fileName={art_id}\n"
              f"{_tb.format_exc()}", file=sys.__stderr__, flush=True)
        return jsonify({
            'error': type(e).__name__,
            'message': str(e),
            'fileName': art_id,
            'traceback': _tb.format_exc(),
        }), 500
    data['filename'] = art_id
    return app.response_class(
        envelopes.envelope_json(data), status=200, mimetype=app.json.mimetype,
    )


def _envelope_here(art_id, session_id, max_rows):
    """The envelope of the stored value *art_id*, read in this process, each
    table in it as its first *max_rows* rows when that is given. Raises
    ``geo_open.ReadInAChild`` for a value this sandbox reads in a process of
    its own.

    Read in the launch folder, as ``/exec`` runs: a raster's relative path
    resolves there. ``chdir_locked`` keeps a concurrent ``/exec`` from
    moving the folder under it, or the other way round."""
    import pandas as _pd

    with chdir_locked(os.environ.get('CURIO_LAUNCH_CWD')):
        # The store, or a project's saved output, read in place from the
        # file its owner's store holds: for a row this session may not
        # read (rows are session-tagged), no row at all, or no readable
        # database - the file is created on first write and can be locked
        # by a concurrent /exec. That file carries no session tag, which
        # is what lets a dashboard - or any second viewer - read an
        # output the producing session no longer owns.
        saved_paths = _saved_paths_of_read(art_id)
        raw = load_artifact(art_id, session_id=session_id, saved_paths=saved_paths, rows=max_rows)
        if request.args.get('only'):
            raw = only(raw, _only())
        if request.args.get('withoutRows'):
            raw = without_rows(raw)
        stored_levels = None
        if isinstance(raw, _pd.DataFrame) and not is_geospatial_frame(raw):
            # Its index levels as its file stores them, as the Arrow route
            # names them. A table's first rows come with theirs.
            stored_levels = stored_table_levels(art_id, session_id=session_id, saved_paths=saved_paths)
        return parseOutput(raw, stored_levels)


def _only():
    """The keys ``/get``'s ``only`` names."""
    return [key for key in request.args.get('only', '').split(',') if key]


def _envelope_read_in_a_child(art_id, session_id, isolation, max_rows=None):
    """``/get``'s answer for a stored value that holds a raster, a bundle, a
    geo table or a node's JSON, read in a process of its own (``reads.read``,
    ``artifact.envelope``), as the account the request names
    (:func:`_read_for`): the envelope that read wrote, streamed from its
    folder, each table in it as its first *max_rows* rows when that is given,
    read no further. A read that answered with a refusal is answered with
    it, and one whose process was stopped, over its memory budget among
    others, 500 ``read-stopped`` in the words that say why
    (``reads.ReadStopped``)."""
    from utk_curio.sandbox import reads

    try:
        result = reads.read(
            "artifact.envelope",
            [reads.artifact(
                art_id, session_id=session_id, saved_path=request.args.get('savedPath') or None, rows=max_rows,
            )],
            {"filename": art_id, "withoutRows": bool(request.args.get('withoutRows')), "only": _only()},
            isolation=isolation, **_read_for(),
        )
    except reads.ReadRefused as refused:
        return jsonify({
            'error': refused.code,
            'message': str(refused),
            'fileName': art_id,
        }), refused.status
    except reads.ReadStopped as stopped:
        return _read_stopped(stopped, '/get', art_id)
    return _streamed(result, reads.ENVELOPE_FILE, mimetype=app.json.mimetype)


def _read_stopped(stopped, route, art_id):
    """The answer of *route* to a read of *art_id* whose process was stopped
    (``reads.ReadStopped``): 500 ``read-stopped`` in its words, which the
    backend relays. An expected stop, so the log gets a line, not a
    traceback."""
    print(f"[sandbox {route}] read stopped  fileName={art_id}: {stopped}", file=sys.__stderr__, flush=True)
    return jsonify({'error': 'read-stopped', 'message': str(stopped), 'meta': None, 'fileName': art_id}), 500


def _streamed(result, name, *, mimetype, headers=None):
    """A response of the file *name* the read *result* made
    (``reads.ReadResult``), streamed from the read's folder. A streamed
    read's folder goes as soon as its file is open, and the file is closed
    when its response ends, read to its end or not
    (``sent_files.folder_removed_once_open``). A file the read did not make,
    or that cannot be opened, is answered 500 ``read-failed``, and one that
    cannot be opened now (``reads.CANNOT_OPEN_NOW``: out of open files among
    the reasons), 503 ``runner-unavailable``, as a read that cannot be made
    now is: it says nothing of the file. Either way the folder goes at
    once."""
    from utk_curio.common.sent_files import folder_removed_once_open
    from utk_curio.sandbox import reads

    body = None
    done = False
    try:
        try:
            body = result.stream(name)
        except reads.ReadFailed as failed:
            return jsonify({'error': 'read-failed', 'message': str(failed), 'meta': None}), 500
        except OSError as unopened:
            if unopened.errno in reads.CANNOT_OPEN_NOW:
                # This server's own open: an ENOMEM here is its passing state,
                # not the file's, so it stays a plain 503, not marked as out of
                # memory (``reads.refusal_of``), which a count would keep as a
                # lasting "no count" (``file_meta.counted``).
                refused = reads.not_opened_now("What this read made", unopened)
                return jsonify({'error': refused.code, 'message': str(refused), 'meta': refused.meta}), refused.status
            return jsonify({
                'error': 'read-failed',
                'message': f"Could not open what this read made: {unopened.strerror or unopened}",
                'meta': None,
            }), 500
        response = folder_removed_once_open(Response(body, mimetype=mimetype, headers=headers), result.close)
        done = True
        return response
    finally:
        if not done:
            if body is not None:
                body.close()
            result.close()


def _read_isolation():
    """The ``runner.IsolationConfig`` this sandbox makes its reads of rasters
    with, in processes of their own, when its isolation is on, the zygote
    started again if it has died since (:func:`_restart_the_zygote_if_it_died`);
    None when it reads in its own process.

    A hosted instance whose isolated runner cannot start refuses the read, as
    ``/exec`` refuses a run, and so does any sandbox whose zygote exited and
    cannot start again: ``reads.ReadRefused``, 503 ``runner-unavailable``,
    saying why."""
    from utk_curio.sandbox import reads

    try:
        isolated = _isolated_runner()
    except RunnerUnavailable as refused:
        raise reads.ReadRefused(503, 'runner-unavailable', str(refused)) from None
    if isolated is None:
        return None
    if not _restart_the_zygote_if_it_died():
        raise reads.ReadRefused(503, 'runner-unavailable', RUNNER_UNAVAILABLE)
    return isolated[1]


def _read_for() -> dict:
    """The account the read the backend asks for is made for, and those
    whose files it reads for it, as ``reads.read`` takes them: what the
    request's ``accounts.ACCOUNT_HEADER`` names (``accounts.read_for``),
    nothing for a read that names none."""
    from utk_curio.sandbox.isolation import accounts

    user_key, library_keys = accounts.read_for(request.headers.get(accounts.ACCOUNT_HEADER))
    return {"user_key": user_key, "library_keys": library_keys}


def _read(kind, inputs, options, isolation):
    """The read *kind* of *inputs* (``reads.read``): in a process of its own
    under *isolation*, as the account the request names (:func:`_read_for`),
    else in this one, in the launch folder, as :func:`_envelope_here`
    reads."""
    from utk_curio.sandbox import reads

    if isolation is not None:
        return reads.read(kind, inputs, options, isolation=isolation, **_read_for())
    with chdir_locked(os.environ.get('CURIO_LAUNCH_CWD')):
        return reads.read(kind, inputs, options)


#: Rows per record batch on the Arrow route: what one fetch holds at a time.
#:
#: The route used to read the whole table, write the whole IPC stream, and copy
#: that into ``bytes``: three copies of the artifact per fetch, and the canvas
#: fetches every output of a run at once. On a four-loader dataflow at 800k
#: polygons each, serving the outputs added 3.7 GB to the sandbox against 1.8 GB
#: for computing them (#408). Streamed, a fetch holds about one batch; the
#: artifacts are written in row groups of the same size (see codec).
ARROW_STREAM_BATCH_ROWS = PARQUET_ROW_GROUP_ROWS


def _arrow_ipc_stream(parquet_file, schema, rows):
    """Yield an Arrow IPC stream of the first ``rows`` rows, a batch at a
    time, under *schema* (``parsers.arrow_page_schema``): a period or an
    interval as its text (``parsers.arrow_page_batch``)."""
    import io

    import pyarrow as pa

    sink = io.BytesIO()

    def drain():
        chunk = sink.getvalue()
        sink.seek(0)
        sink.truncate(0)
        return chunk

    with pa.ipc.new_stream(sink, schema) as writer:
        yield drain()
        remaining = rows
        for batch in parquet_file.iter_batches(batch_size=ARROW_STREAM_BATCH_ROWS):
            if remaining <= 0:
                break
            if batch.num_rows > remaining:
                batch = batch.slice(0, remaining)
            writer.write_batch(arrow_page_batch(batch, schema))
            remaining -= batch.num_rows
            yield drain()
    # Closing the writer wrote the end-of-stream marker.
    yield drain()


def _json_header(name, value, *, of="table", beside="its Arrow rows", allow_nan=True):
    """The JSON of *value* as the header *name*, held to one header line the
    backend reads (``reads.json_in_a_header``): one past it raises
    ``reads.ReadRefused`` in words that name the header, the *of* it
    describes and what it goes *beside*: a stored table's Arrow rows, or a
    raster's GeoTIFF (:func:`get_raster`), whose description takes no NaN or
    infinity (*allow_nan* False: ``ValueError``)."""
    return _own_reads.json_in_a_header(
        name, value, what=f"This {of}'s {name} header", beside=beside, allow_nan=allow_nan,
    )


def _get_artifact_arrow(art_id, session_id, max_rows_param, *, allow_geometry=False):
    """Serve a tabular artifact as an Arrow IPC stream.

    Streamed from the stored parquet a batch at a time, never the whole
    table in memory. A column of periods or of intervals goes as its text,
    one batch at a time (``parsers.arrow_page_batch``), on a plain table and
    on a GeoDataFrame. Non-tabular kinds -> 415 so clients can fall back to
    the JSON path, and so does a table whose column types, or a geo table
    whose metadata, take more JSON than one header line the backend reads
    holds (:func:`_json_header`).
    """
    import traceback as _tb
    try:
        parquet_file, kind, frame_metadata, encoded_object_columns, crs = (
            open_tabular_arrow_from_duckdb(
                art_id, session_id=session_id, allow_geometry=allow_geometry
            )
        )
    except KeyError as e:
        return jsonify({
            'error': 'KeyError',
            'message': str(e),
            'fileName': art_id,
        }), 404
    except ValueError as e:
        return jsonify({
            'error': 'not_acceptable',
            'message': str(e) + '; re-request without the Arrow Accept header.',
            'fileName': art_id,
        }), 415
    except Exception as e:
        # The name of the failure alone: the backend relays this route's
        # answer as it is, and what the read said of where it looked goes to
        # this process's log, as /get's JSON failures do.
        print(f"[sandbox /get arrow] failed  fileName={art_id}\n"
              f"{_tb.format_exc()}", file=sys.__stderr__, flush=True)
        return jsonify({
            'error': type(e).__name__,
            'fileName': art_id,
        }), 500

    table_schema = parquet_file.schema_arrow
    rows = parquet_file.metadata.num_rows
    total_rows = None
    if max_rows_param is not None:
        max_rows = int(max_rows_param)
        if rows > max_rows:
            total_rows = rows
            rows = max_rows

    headers = {
        'X-Curio-Kind': kind,
        'X-Curio-Filename': art_id,
        # How many rows the stream carries. A stream cut short still decodes
        # (to fewer rows, and no error), so the client checks it against this.
        'X-Curio-Rows': str(rows),
    }
    # The dtypes the JSON envelope carries as `schema`. Read from the parquet
    # file's own pandas metadata, so this route still materialises nothing.
    # They, a geo table's metadata, which node code sets, and the lists of
    # columns below each go in one header line the backend reads
    # (_json_header); past it the table is refused with 415, as a kind this
    # route does not send is.
    try:
        schema = arrow_frame_schema(table_schema)
        if schema:
            headers['X-Curio-Schema'] = _json_header('X-Curio-Schema', schema)
        if kind == 'geodataframe' and frame_metadata:
            headers['X-Curio-Frame-Metadata'] = _json_header('X-Curio-Frame-Metadata', frame_metadata)
        if kind == 'geodataframe' and crs:
            # The name its coordinate system was stored with (codec.crs_name):
            # the definition in the file can hold another code, or none.
            headers['X-Curio-Crs'] = _json_header('X-Curio-Crs', crs)
        if encoded_object_columns:
            # A JSON list of the names of the columns in the file: a name can
            # hold a comma, and a label that is not text was named by itself
            # before the file kept the labels (codec._restore_frame_from_parquet).
            headers['X-Curio-Encoded-Object-Columns'] = _json_header(
                'X-Curio-Encoded-Object-Columns', [str(name) for name in encoded_object_columns],
            )
        if kind == 'dataframe':
            # The JSON envelope's indexColumns and resettableIndexColumns, read
            # from the file's pandas key as the JSON route reads them
            # (parsers.stored_table_levels): JSON lists of the levels' columns.
            levels, resettable = stored_index_levels(table_schema)
            headers['X-Curio-Index-Columns'] = _json_header('X-Curio-Index-Columns', levels)
            headers['X-Curio-Resettable-Index-Columns'] = _json_header(
                'X-Curio-Resettable-Index-Columns', resettable,
            )
    except _own_reads.ReadRefused as refused:
        parquet_file.close()
        return jsonify({
            'error': 'not_acceptable',
            'message': str(refused).rstrip('.') + '; re-request without the Arrow Accept header.',
            'fileName': art_id,
        }), 415
    if total_rows is not None:
        headers['X-Curio-Preview'] = 'true'
        headers['X-Curio-Preview-Rows'] = str(rows)
        headers['X-Curio-Total-Rows'] = str(total_rows)

    return Response(
        _arrow_ipc_stream(parquet_file, arrow_page_schema(table_schema), rows),
        mimetype=ARROW_IPC_MIME, headers=headers,
    )

# Isolation is resolved on the first /exec or read of a raster, and cached
# once decided. Resolving per request would repeat the capability probe and
# the warning on every node.
# None means "not resolved yet"; False means "resolved to the in-process path".
# A hosted instance whose zygote did not start, or whose platform cannot
# isolate, keeps None, so its next run or read resolves and tries the start
# again.
_isolation_state = None
_isolation_lock = __import__('threading').Lock()


def _reads_go_to_children():
    """Whether this sandbox makes the reads ``geo_open.IN_A_CHILD`` names
    only in processes of their own (``reads/geo_open.py``): while its
    isolation is on, as resolved, else as its environment asks for it,
    without starting the zygote for it. A start whose isolation the platform
    cannot give counts as on, so such a read fails rather than being made
    here."""
    state = _isolation_state
    if state is not None:
        return bool(state)
    from utk_curio.sandbox.isolation import mode as isolation_mode

    requested, _hosted = isolation_mode.mode_from_environment()
    if str(requested or "").strip().lower() != isolation_mode.FORK:
        return False
    try:
        resolved, _reason = isolation_mode.resolve_from_environment()
    except isolation_mode.IsolationUnavailable:
        return True
    return resolved == isolation_mode.FORK


geo_open.mark_server("sandbox", _reads_go_to_children)
# The reads this server's own code makes, such as the one that tells the
# outputs a large stored wrapper names (staging._wrapper_refs), are made as
# its routes' reads are.
_own_reads.serve_own_reads_with(_read_isolation)


def _isolated_runner():
    """Return ``(callable, config)`` when isolation is active, else None.

    A local launch falls back to the in-process path, loudly, when isolation
    cannot be had or the zygote cannot be started: degrading beats failing
    there. A hosted instance whose isolation resolves to fork never runs node
    code in this process: where a local launch falls back, it raises
    :class:`RunnerUnavailable`, which ``/exec`` answers as a refused run, and
    it keeps nothing, so the next run tries the start again.
    ``sandbox/server.py`` refuses to boot a hosted instance whose platform
    cannot isolate (``mode.resolve_mode``), but the zygote first starts on the
    first run, after the boot.

    ``_isolation_lock`` serializes the start, so a burst of runs starts one
    zygote. A run waits for the lock a second at a time, and when a start
    fails meanwhile it is refused with it within a second: it neither starts
    another nor waits through another run's start
    (``lifecycle.hold_for_a_start``, which a start again after the zygote
    exited waits with too).

    Isolation that resolves off (``CURIO_ISOLATION=off``, which the launcher
    also writes when it resolves ``auto``) runs node code in this process,
    hosted or not, as the sandbox logged when it started and ``/version``
    reports.
    """
    global _isolation_state

    if _isolation_state is not None:
        return _isolation_state or None

    try:
        held = lifecycle.hold_for_a_start(_isolation_lock, _failed_starts, lambda: _isolation_state is not None)
    except lifecycle.FailedWhileWaiting:
        raise RunnerUnavailable(RUNNER_UNAVAILABLE) from None
    if not held:
        return _isolation_state or None
    try:
        from utk_curio.sandbox.isolation import mode as isolation_mode

        hosted = isolation_mode.mode_from_environment()[1]
        try:
            resolved, reason = isolation_mode.resolve_from_environment()
        except isolation_mode.IsolationUnavailable as exc:
            # server.py refuses to boot a hosted instance in this state, and
            # its runs are refused here too; a local launch runs them in
            # process.
            print(f"[isolation] {exc}", file=sys.__stderr__, flush=True)
            if hosted:
                metrics.record_error(
                    summary="Node isolation is unavailable",
                    detail=f"{exc}\n\nNode runs are refused; each run asks again.",
                )
                raise RunnerUnavailable(ISOLATION_UNAVAILABLE) from None
            _isolation_state = False
            return None

        isolation_mode.warn_once(reason)

        if resolved != isolation_mode.FORK:
            _isolation_state = False
            return None

        from utk_curio.sandbox.isolation import runner

        # Filesystem permissions are handled at startup, in sandbox/server.py,
        # not here. A misconfiguration has to fail the *boot*: raising from a
        # request handler would surface as a 500, and /exec promises to report
        # every failure as stderr at 200.
        config = runner.IsolationConfig.from_environment()
        try:
            lifecycle.ensure_running(
                config,
                exec_user=os.environ.get('CURIO_EXEC_USER') or None,
                require_seccomp=hosted,
            )
        except Exception as exc:  # noqa: BLE001 - refuse or degrade, never a 500
            if hosted:
                print(
                    f"[isolation] could not start the execution zygote, so this run "
                    f"is refused and the next run tries again: {exc}",
                    file=sys.__stderr__, flush=True,
                )
                metrics.record_error(
                    summary="Could not start the execution zygote",
                    detail=f"{exc}\n\nNode runs are refused until it starts; the next run tries again.",
                )
                _failed_starts.count += 1
                raise RunnerUnavailable(RUNNER_UNAVAILABLE) from None
            print(
                f"[isolation] could not start the execution zygote, falling back "
                f"to in-process execution: {exc}",
                file=sys.__stderr__, flush=True,
            )
            metrics.record_error(
                summary="Could not start the execution zygote",
                detail=f"{exc}\n\nNode execution fell back to the in-process path.",
            )
            _isolation_state = False
            return None

        import atexit
        atexit.register(lifecycle.shutdown)

        print(
            f"[isolation] node execution is isolated "
            f"(memory={config.limits['memory_mb']}MB, "
            f"timeout={config.wall_timeout}s, "
            f"parallelism={config.parallelism})",
            file=sys.__stderr__, flush=True,
        )
        _isolation_state = (runner.execute_isolated, config)
        return _isolation_state
    finally:
        _isolation_lock.release()


class RunnerUnavailable(RuntimeError):
    """A hosted instance cannot run node code now: its isolated runner did not
    start, or its platform cannot isolate, and it runs node code nowhere else.
    The message is what a refused run's stderr says."""


#: What a run a hosted instance refuses says on its stderr when its isolated
#: runner did not start.
RUNNER_UNAVAILABLE = (
    "Node code cannot run now: Curio could not start its isolated runner. "
    "Try again in a moment, or tell the server's administrator."
)

#: What it says when its platform cannot isolate node code, which no start
#: changes.
ISOLATION_UNAVAILABLE = (
    "Node code cannot run now: this Curio cannot isolate node code on its platform. "
    "Tell the server's administrator."
)


# How many starts of the zygote failed on a hosted instance. A run reads it
# before it waits for _isolation_lock: when it moved meanwhile, a start failed
# while the run waited, and the run is refused with it.
_failed_starts = lifecycle.StartFailures()


def _refused_run(why):
    """The reply to a run refused before any of the node's code ran, as
    ``/exec`` answers every failure: at 200, with *why* on its stderr and no
    output, marked as refused (``run_place.REFUSED``), so the backend reads
    it as the sandbox's and not the node's."""
    return {
        'stdout': [], 'stderr': why, 'output': {'path': '', 'dataType': 'str'},
        run_place.REFUSED: 'runner-unavailable',
    }


def _restart_the_zygote_if_it_died():
    """Start the execution zygote again when it has exited since it started.
    Returns whether it runs: False when it exited and could not start again.

    Only the first isolated run starts it, and the runner that run resolved
    is kept, so a zygote that died used to stay dead: every isolated run
    after it failed with "could not reach the execution zygote" until the
    sandbox restarted. Each isolated run asks first, on its own thread, while
    its reply keeps the backend's connection busy through the new zygote's
    imports.

    A start that fails is logged, never raised, and never sends node code to
    this process: the run or read that asked is refused, as one is when the
    isolated runner did not start (``RUNNER_UNAVAILABLE``), and the next one
    tries again. A run that waited while another's start failed is refused
    with it, and the monitor records the failure once.
    """
    try:
        lifecycle.restart_if_exited()
    except lifecycle.FailedWhileWaiting:
        # The run whose start failed logged it and recorded it.
        return False
    except Exception as exc:  # noqa: BLE001 - the run is refused, never a 500
        print(
            f"[isolation] could not restart the execution zygote: {exc}",
            file=sys.__stderr__, flush=True,
        )
        metrics.record_error(
            summary="Could not restart the execution zygote",
            detail=f"{exc}\n\nNode runs are refused until it starts; the next run tries again.",
        )
        return False
    return True


@app.route('/artifact-meta', methods=['GET'])
@require_sandbox_token
@holds_duckdb
def artifact_meta():
    """The stored row for one artifact, without opening the database file.

    This exists so the backend never opens curio_data.duckdb itself. DuckDB
    allows a single cross-process writer, so every backend read-only open had
    to be fitted around the sandbox closing its write handle between runs --
    which is why the handle was released after every execution, and why an
    auto-install that happened to collide with a node run silently read
    nothing and moved on. With the read served here, the sandbox keeps one
    connection for its lifetime and nothing contends for the file.

    Returns the same columns the backend used to SELECT for itself; a missing
    artifact is a 404 rather than an error, because "not there" is an ordinary
    answer for a caller resolving an id it merely hopes is an artifact. Also
    ``keptRun``: whether a kept run made it (``common/kept_sessions.py``),
    never the session itself. An output of the account's result that the
    session the request names tells (:func:`_read_session`,
    ``util/results.py``) is answered as a row is, its file by its whole path;
    any other comes from the store, whoever made it.
    """
    art_id = request.args.get('fileName')
    if not art_id:
        abort(400, "fileName is required")

    from utk_curio.common.kept_sessions import is_kept_session
    from utk_curio.sandbox.util import results
    from utk_curio.sandbox.util.db import get_read_connection

    session_id = _read_session()
    row = results.row(art_id, session_id)
    if row is None:
        row = get_read_connection().execute(
            "SELECT kind, value_int, value_float, value_str, value_json, session_id "
            "FROM artifacts WHERE id = ?",
            [art_id],
        ).fetchone()
        if row is None:
            return jsonify({'error': 'not found', 'fileName': art_id}), 404
        session_id = row[5]

    kind, value_int, value_float, value_str, value_json = row[:5]
    return jsonify({
        'kind': kind,
        'value_int': value_int,
        'value_float': value_float,
        'value_str': value_str,
        'value_json': value_json,
        'keptRun': is_kept_session(session_id),
    })


@app.route('/artifacts/wraps', methods=['GET'])
@require_sandbox_token
@holds_duckdb
def artifacts_wraps():
    """``{"wraps": [names], "rasters": [[name, part]]}``: the outputs
    ``fileName`` names when it holds a persisted ``outputs`` wrapper.
    ``wraps``, those a run whose input it is reads too, which the backend
    asks before it decides a run's session and the sessions it names for the
    run's inputs; ``rasters``, the output each Python node's raster it holds
    was read from, with its part there, which the backend asks for a
    dashboard's map. Both empty for any other artifact, or none; null for a
    wrapper whose JSON is refused, which it cannot describe. Read under the
    session the request names (:func:`_read_session`), or under none; with no
    row that may be read so, the saved output's own file ``savedPath`` names,
    which a run reads in its place (``staging.outputs_it_names``)."""
    from utk_curio.sandbox.util.staging import outputs_it_names

    art_id = request.args.get('fileName')
    if not art_id:
        abort(400, "fileName is required")
    return jsonify(outputs_it_names(art_id, request.args.get('savedPath') or None, session_id=_read_session()))


#: The most sessions one call to the routes below names.
MAX_SESSIONS_PER_CALL = 500


def _kept_sessions_from_body():
    """The ``sessionIds`` a call names: each a session a kept run made
    (``common/kept_sessions.py``). Any other id is refused, so nothing here
    can reach a sign-in's artifacts."""
    from utk_curio.common.kept_sessions import is_kept_session

    body = request.get_json(silent=True) or {}
    session_ids = body.get('sessionIds')
    if not isinstance(session_ids, list) or len(session_ids) > MAX_SESSIONS_PER_CALL:
        abort(400, f"sessionIds must list at most {MAX_SESSIONS_PER_CALL} sessions")
    if not all(is_kept_session(session_id) for session_id in session_ids):
        abort(400, "only a kept run's sessions can be named")
    return session_ids


@app.route('/artifact-sessions/describe', methods=['POST'])
@require_sandbox_token
@holds_duckdb
def artifact_sessions_describe():
    """The artifacts of each named session, by id, and the bytes they hold."""
    return jsonify({'sessions': describe_session_artifacts(_kept_sessions_from_body())})


@app.route('/artifact-sessions/forget', methods=['POST'])
@require_sandbox_token
@holds_duckdb
def artifact_sessions_forget():
    """Delete the artifacts of the named sessions, their rows and files."""
    return jsonify({'forgotten': forget_session_artifacts(_kept_sessions_from_body())})


@app.route('/artifact-sessions/copy', methods=['POST'])
@require_sandbox_token
@holds_duckdb
def artifact_sessions_copy():
    """Copy outputs into accounts, as a copy of a dataflow gets its results:
    each of ``copies``, ``{"ids", "session", "to"}``, keeps the outputs ``ids``
    names, as a read under ``session`` finds them, as the result ``to`` names,
    a kept session of an account's (``util/results.copy``). Answers ``copied``,
    what was kept of each by its ``to``, ``{"ids", "bytes"}``, and ``failed``,
    why nothing was of any other: one copy that cannot be made is in no
    other's way. A raster ready for a map has its copy ready too
    (``map_tiles.prepare_copies``)."""
    from utk_curio.common.kept_sessions import account_of
    from utk_curio.sandbox.app import map_tiles
    from utk_curio.sandbox.util import results

    body = request.get_json(silent=True)
    copies = body.get('copies') if isinstance(body, dict) else None
    if not isinstance(copies, list) or len(copies) > MAX_SESSIONS_PER_CALL or not all(
        isinstance(copy, dict) and isinstance(copy.get('ids'), list) and copy['ids']
        and all(isinstance(art_id, str) and art_id for art_id in copy['ids'])
        and isinstance(copy.get('session'), str) and copy['session']
        and account_of(copy.get('to')) is not None for copy in copies
    ):
        abort(400, "copies must list outputs, the session they are read under and the account's session they go to")
    copied, failed, rasters = {}, {}, []
    for copy in copies:
        try:
            copied[copy['to']], held = results.copy(copy['ids'], copy['session'], copy['to'])
            rasters += held
        except KeyError:
            failed[copy['to']] = 'it is gone'
        except OSError as unwritten:
            failed[copy['to']] = unwritten.strerror or str(unwritten)
        except Exception as error:  # noqa: BLE001 - the others are copied all the same
            print(f"[sandbox /artifact-sessions/copy] {type(error).__name__}: {error}", file=sys.__stderr__, flush=True)
            failed[copy['to']] = 'it could not be read'
    map_tiles.prepare_copies(rasters)
    return jsonify({'copied': copied, 'failed': failed})


@app.route('/artifact-sessions/store', methods=['POST'])
@require_sandbox_token
@holds_duckdb
def artifact_sessions_store():
    """Keep ``value``, what a viewer's page made of a step only a browser
    runs, as an artifact of the kept session ``sessionId``: the one store
    the value is written to as it came, never run as code. Answers the
    ``output`` a step's run answers, ``{path, dataType}``, or 503 when its
    table could not be written now (:func:`_not_written_now`). A value nested
    deeper than the store writes it, a list or dict past its walk or a geo
    table's ``metadata`` (``codec.NESTED_TOO_DEEP_TO_WRITE``,
    ``codec.METADATA_NESTED_TOO_DEEP``), is refused with 400, in JSON that
    says so, and nothing of it is kept. A page's value goes in no account, so
    neither does a session that names one."""
    from utk_curio.common.kept_sessions import account_of, is_kept_session
    from utk_curio.sandbox.util.codec import (
        METADATA_NESTED_TOO_DEEP, NESTED_TOO_DEEP_TO_WRITE, TableNotWritten, detect_kind,
    )
    from utk_curio.sandbox.util.parsers import save_to_duckdb

    body = request.get_json(silent=True) or {}
    session_id = body.get('sessionId')
    if not is_kept_session(session_id) or account_of(session_id) is not None:
        abort(400, "only a kept run's sessions can be named")
    value = body.get('value')
    if not isinstance(value, dict):
        abort(400, "value must be an object")
    node_type = body.get('nodeType') if isinstance(body.get('nodeType'), str) else None
    kept, kind = value, None
    if value.get('dataType') in STORABLE_KINDS and 'layerName' not in value:
        # Rows a node made in the browser: kept as a frame, as /artifacts/store
        # keeps them, so a Python node after it reads a frame, not their envelope.
        # An Autark layer keeps its envelope, which names the layer.
        try:
            kept, kind = stored_frame(value), value['dataType']
        except Exception as e:  # noqa: BLE001 - what the rows lack is the page's to fix
            abort(400, f"value's data is not a {value['dataType']}: {type(e).__name__}: {e}")
    try:
        path = save_to_duckdb(kept, node_id=node_type, session_id=session_id)
    except TableNotWritten as unwritten:
        return _not_written_now(unwritten)
    except ValueError as refused:
        if str(refused) not in (NESTED_TOO_DEEP_TO_WRITE, METADATA_NESTED_TOO_DEEP):
            raise
        # JSON, so the backend can hand the page these words.
        return jsonify({'error': str(refused)}), 400
    return jsonify({'output': {'path': path, 'dataType': kind or detect_kind(value)}})


#: The kinds of rows a node made in the browser that ``/artifacts/store`` keeps.
STORABLE_KINDS = ('dataframe', 'geodataframe')


def _not_written_now(unwritten):
    """The answer of the two routes that keep what a page made in the store,
    when the store could not keep it now (``codec.TableNotWritten``): its
    table, its JSON, its rows or their commit failing out of room, past a
    quota, for an input or output error or past the largest file the
    process may write. 503, in its words, as a read is refused when a write
    of its own fails so
    (``reads.written_now``). The routes catch no other error of the write,
    and a write refused its folder's permissions answers 500
    (``test_duckdb_spill_folders.py``)."""
    return jsonify({'error': str(unwritten)}), 503


def stored_frame(value):
    """The frame *value* holds, ``{dataType, data}`` as a node hands rows on:
    rebuilt as an input layer is (``parsers.parseInput``), with the columns'
    own types and the coordinate system its FeatureCollection names by its
    authority code (``geo_open.in_authority_crs``). Rows that name a system
    pyproj does not know are read with none, as an input layer's are
    (``input_layers._frame_of_record``)."""
    from utk_curio.sandbox.util.input_layers import _crs_named_by
    from utk_curio.sandbox.util.parsers import parseInput

    frame = parseInput(value)
    if value['dataType'] == 'dataframe':
        # parse_dataframe makes every column an object column.
        return frame.infer_objects()
    declared = _crs_named_by(value['data'])
    if declared and frame.crs is None and 'geometry' in frame.columns:
        frame = geo_open.in_authority_crs(frame, declared)
    return frame


@app.route('/artifacts/store', methods=['POST'])
@require_sandbox_token
@holds_duckdb
def artifacts_store():
    """Keep ``value``, rows a node made in the browser (``{dataType, data}``,
    a dataframe or a geodataframe), as a frame artifact of the session
    ``sessionId``, as a run keeps its output: a reference to it is what a
    Python or JavaScript node reads, and what a save records. Answers
    ``{output: {path, dataType}}``, or 503 when the table could not be
    written now (:func:`_not_written_now`)."""
    from utk_curio.common.kept_sessions import is_kept_session
    from utk_curio.sandbox.util.codec import TableNotWritten
    from utk_curio.sandbox.util.parsers import save_to_duckdb

    def refused(message):
        # JSON, so the backend can hand the reason to the node that asked.
        return jsonify({'error': message}), 400

    body = request.get_json(silent=True) or {}
    session_id = body.get('sessionId')
    if not isinstance(session_id, str) or not session_id:
        return refused("sessionId must name the session the rows are kept for")
    if is_kept_session(session_id):
        return refused("a kept run's session keeps a page's result through /artifact-sessions/store")
    value = body.get('value')
    if not isinstance(value, dict) or value.get('dataType') not in STORABLE_KINDS:
        return refused(f"The output must be an object whose dataType is {' or '.join(STORABLE_KINDS)}.")
    try:
        frame = stored_frame(value)
    except Exception as e:  # noqa: BLE001 - what the rows lack is the caller's to fix
        return refused(f"The output's data is not a {value['dataType']}: {type(e).__name__}: {e}")
    node_type = body.get('nodeType') if isinstance(body.get('nodeType'), str) else None
    try:
        path = save_to_duckdb(frame, node_id=node_type, session_id=session_id)
    except TableNotWritten as unwritten:
        return _not_written_now(unwritten)
    return jsonify({'output': {'path': path, 'dataType': value['dataType']}})


#: The most sessions one call to ``/artifacts/readable`` names, its ``reads``'
#: and its ``sessions`` together: an account's sign-ins fit.
MAX_READ_SESSIONS_PER_CALL = 10_000


def _named_sessions(value) -> list | None:
    """The sessions a call names for one read: a session, or a list of them,
    possibly empty. None when *value* is neither."""
    if isinstance(value, str):
        return [value] if value else None
    if isinstance(value, list) and all(isinstance(session, str) and session for session in value):
        return value
    return None


@app.route('/artifacts/readable', methods=['POST'])
@require_sandbox_token
@holds_duckdb
def artifacts_readable():
    """Which of the artifacts a call names each may be read: ``reads`` maps
    an artifact id to the session it is read under, or to a list of
    sessions, and ``sessions``, when given, lists sessions every id is read
    under; the answer lists the ids one of them may read
    (``parsers.readable_artifacts``). The backend asks before it reads or
    installs an output a request names, and, for a reader with no sign-in,
    an output its account vouches for. A kept run's session could read what
    every kept run made in the store, so it reads only the ids it is named for."""
    from utk_curio.common.kept_sessions import is_kept_session
    from utk_curio.sandbox.util.parsers import readable_artifacts

    body = request.get_json(silent=True) or {}
    reads = body.get('reads')
    if not isinstance(reads, dict) or len(reads) > MAX_SESSIONS_PER_CALL:
        abort(400, f"reads must map at most {MAX_SESSIONS_PER_CALL} artifacts to sessions")
    named = {art_id: _named_sessions(sessions) for art_id, sessions in reads.items()}
    if not all(isinstance(art_id, str) and art_id and sessions is not None for art_id, sessions in named.items()):
        abort(400, "each read names an artifact and its sessions")
    shared = body.get('sessions', [])
    if _named_sessions(shared) is None or isinstance(shared, str):
        abort(400, "sessions must list sessions")
    if any(is_kept_session(session) for session in shared):
        abort(400, "a kept run's session reads only the artifacts it is named for")
    if sum(len(sessions) for sessions in named.values()) + len(shared) > MAX_READ_SESSIONS_PER_CALL:
        abort(400, f"a call names at most {MAX_READ_SESSIONS_PER_CALL} sessions")
    return jsonify({'readable': readable_artifacts(named, shared)})


#: The most recent time a sweep may name: what the store made in the last day
#: is never swept, whatever a caller asks.
MIN_SWEEP_AGE_MS = 24 * 3600 * 1000


@app.route('/artifacts/sweep', methods=['POST'])
@require_sandbox_token
def artifacts_sweep():
    """Delete what the store holds that was made before ``madeBefore``, epoch
    milliseconds, and no kept run holds (``parsers.forget_made_before``), but
    what the kept sessions ``keep`` lists made, then the sources of map tiles
    that are done with, a raster's whose file went among them
    (``map_tiles.sweep``). The store's connection is held for the first alone,
    since the second looks at files."""
    import time

    from utk_curio.common.kept_sessions import is_kept_session
    from utk_curio.sandbox.app import map_tiles
    from utk_curio.sandbox.util.parsers import forget_made_before

    body = request.get_json(silent=True) or {}
    made_before = body.get('madeBefore')
    if isinstance(made_before, bool) or not isinstance(made_before, int) or made_before < 0:
        abort(400, "madeBefore must be a time in epoch milliseconds")
    if made_before > int(time.time() * 1000) - MIN_SWEEP_AGE_MS:
        abort(400, "the store keeps what it made in the last day")
    keep = body.get('keep', [])
    if not isinstance(keep, list) or not all(is_kept_session(session) for session in keep):
        abort(400, "keep must list the sessions of kept runs")
    with connection_in_use():
        forgotten = forget_made_before(made_before, keep)
    return jsonify({'forgotten': forgotten, 'mapTiles': map_tiles.sweep()})


@app.route('/raster', methods=['GET'])
@require_sandbox_token
@holds_duckdb
def get_raster():
    """A raster artifact as GeoTIFF bytes, for an Autark node to load.

    ``part`` picks one raster out of a Python tuple, or a dict counted as the
    canvas counts it (``rasters.raster_part``). ``maxCells`` and
    ``maxSide`` are what the caller can load: a larger raster is answered 413
    with its description, and nothing is written. The description of a served
    raster rides in the ``X-Curio-Raster`` header (see util/rasters.py), held
    to one header line the backend reads (:func:`_json_header`): one past it
    is refused, 400 ``too-large``, in words, and nothing is sent.

    The read ``artifact.raster`` writes it (``sandbox/reads``): in a process
    of its own when this sandbox's isolation is on, several at once, else in
    this process. A raster that cannot be read is answered 422,
    ``unreadable``, with GDAL's words. The GeoTIFF is streamed from the
    read's folder, which goes as soon as the GeoTIFF is open (``_streamed``).
    """
    from utk_curio.sandbox import reads

    art_id = request.args.get('fileName')
    if not art_id:
        abort(400, "fileName is required")
    try:
        part = request.args.get('part')
        part = int(part) if part not in (None, '') else None
        max_cells = int(request.args.get('maxCells') or 0) or None
        max_side = int(request.args.get('maxSide') or 0) or None
    except ValueError:
        abort(400, "part, maxCells and maxSide are whole numbers")
    return _a_raster_read(
        '/raster', "artifact.raster", art_id, {"part": part, "maxCells": max_cells, "maxSide": max_side},
        reads.RASTER_FILE, 'image/tiff', "its GeoTIFF",
    )


@app.route('/raster-picture', methods=['GET'])
@require_sandbox_token
@holds_duckdb
def get_raster_picture():
    """The picture an agent sees of a raster artifact, a JPEG
    (``artifact.raster_picture``): the raster ``/raster`` reads, named as
    it names one (``fileName``, ``part``, ``savedPath``) and read under the
    same session, drawn in the read's process. ``maxCells`` and ``maxSide``
    are required, whole numbers from 1, else the request is refused, 400: a
    larger raster is answered 413 with its description, and nothing is
    drawn. The description of the raster drawn rides in the
    ``X-Curio-Raster`` header, and a refusal is answered, as ``/raster``
    answers them (:func:`_a_raster_read`)."""
    from utk_curio.sandbox.reads import media

    art_id = request.args.get('fileName')
    if not art_id:
        abort(400, "fileName is required")
    try:
        part = request.args.get('part')
        part = int(part) if part not in (None, '') else None
        max_cells = int(request.args.get('maxCells') or 0)
        max_side = int(request.args.get('maxSide') or 0)
    except ValueError:
        abort(400, "part, maxCells and maxSide are whole numbers")
    if max_cells < 1 or max_side < 1:
        abort(400, "maxCells and maxSide are whole numbers from 1")
    return _a_raster_read(
        '/raster-picture', "artifact.raster_picture", art_id,
        {"part": part, "maxCells": max_cells, "maxSide": max_side}, media.PICTURE_FILE, 'image/jpeg', "its picture",
    )


def _a_raster_read(route, kind, art_id, options, name, mimetype, beside):
    """The answer of *route* to the read *kind* of the raster artifact
    *art_id*, with *options*, under the session the request names
    (:func:`_read_session`), or from the saved output's file it names
    (``savedPath``): the file *name* the read wrote, streamed as *mimetype*
    from the read's folder, which goes as soon as the file is open
    (:func:`_streamed`), with what the read says of the raster in the
    ``X-Curio-Raster`` header, held to one header line the backend reads
    (:func:`_json_header`), whose refusal says it goes *beside* that file.
    A refusal is answered with its status and
    ``{error, message, meta, fileName}``; an artifact that is not there,
    404 ``not-found``; a read stopped, 500 ``read-stopped``
    (:func:`_read_stopped`); any other failure, 500 with its words."""
    import traceback as _tb

    from utk_curio.sandbox import reads
    from utk_curio.sandbox.util.rasters import RASTER_META_HEADER, RasterRefused

    session_id = _read_session()
    try:
        result = _read(
            kind,
            [reads.artifact(art_id, session_id=session_id, saved_path=request.args.get('savedPath') or None)],
            {**options, "name": art_id},
            _read_isolation(),
        )
        try:
            headers = {RASTER_META_HEADER: _json_header(
                RASTER_META_HEADER, result.json if isinstance(result.json, dict) else {},
                of="raster", beside=beside, allow_nan=False,
            )}
        except (ValueError, reads.ReadRefused):
            result.close()
            raise
    except (RasterRefused, reads.ReadRefused) as refused:
        return jsonify({
            'error': refused.code,
            'message': str(refused),
            'meta': refused.meta,
            'fileName': art_id,
        }), refused.status
    except KeyError:
        return jsonify({
            'error': 'not-found',
            'message': f'no raster artifact {art_id}',
            'fileName': art_id,
        }), 404
    except reads.ReadStopped as stopped:
        return _read_stopped(stopped, route, art_id)
    except Exception as e:
        print(f"[sandbox {route}] failed  fileName={art_id}\n"
              f"{_tb.format_exc()}", file=sys.__stderr__, flush=True)
        return jsonify({
            'error': type(e).__name__,
            'message': str(e),
            'fileName': art_id,
        }), 500
    return _streamed(result, name, mimetype=mimetype, headers=headers)


@app.route('/output-match', methods=['POST'])
@require_sandbox_token
@holds_duckdb
def output_match():
    """The key values of the rows of a stored table a selection names, as
    JSON: those one condition on a column holds, those of the n rows with
    the largest or the smallest values of a column, or those of a list the
    key column holds, with how many rows hold them (``reads/matches.py``).
    The stored output is named as ``/raster`` names its raster, and the
    body's ``match`` says which rows. A body that names ``checks`` instead,
    a list, asks what each of an agent's checks answers on the whole table
    (``reads/checks.py``); a body that names both is refused.

    The read ``output.match``, or ``output.check``, finds them
    (``sandbox/reads``): in a process of its own when this sandbox's
    isolation is on, several at once, else in this process. A refusal is
    answered with its status, code and words.
    """
    import traceback as _tb

    from utk_curio.sandbox import reads

    art_id = request.args.get('fileName')
    if not art_id:
        abort(400, "fileName is required")
    body = request.get_json(silent=True)
    if isinstance(body, dict) and 'checks' in body:
        if 'match' in body or not isinstance(body['checks'], list):
            abort(400, "a read names its match or its checks, a list")
        kind, options, answer = "output.check", {"checks": body['checks']}, reads.CHECK_FILE
    else:
        match = body.get('match') if isinstance(body, dict) else None
        if not isinstance(match, dict):
            abort(400, "match is required")
        kind, options, answer = "output.match", match, reads.MATCH_FILE
    session_id = _read_session()
    try:
        result = _read(
            kind,
            [reads.artifact(art_id, session_id=session_id, saved_path=request.args.get('savedPath') or None)],
            options,
            _read_isolation(),
        )
    except reads.ReadRefused as refused:
        return jsonify({
            'error': refused.code,
            'message': str(refused),
            'meta': refused.meta,
            'fileName': art_id,
        }), refused.status
    except KeyError:
        return jsonify({
            'error': 'not-found',
            'message': f'no stored output {art_id}',
            'fileName': art_id,
        }), 404
    except reads.ReadStopped as stopped:
        return _read_stopped(stopped, '/output-match', art_id)
    except Exception as e:
        print(f"[sandbox /output-match] failed  fileName={art_id}\n"
              f"{_tb.format_exc()}", file=sys.__stderr__, flush=True)
        return jsonify({
            'error': type(e).__name__,
            'message': str(e),
            'fileName': art_id,
        }), 500
    return _streamed(result, answer, mimetype=app.json.mimetype)


@app.route('/network', methods=['POST'])
@require_sandbox_token
@holds_duckdb
def map_network():
    """What the lines a map draws from a node's stored input answer, as JSON
    (``reads/networks.py``): where they do not join, for ``network.check``, the
    edits that mend them, for ``network.fix``, those a package's tool gave, as
    the Map Editor's code takes them, or the key values of those a selection
    names, for ``view.select``. The body names the input as
    ``/exec``'s does (``file_path``, ``dataType``, ``input_slots`` and
    ``saved_paths``, a saved file read as the kind its first bytes say), and
    its ``network`` holds the Map Editor's settings, the layers of the map's
    document and the one ask.

    The read ``map.network`` answers it (``sandbox/reads``), as
    ``output.match`` answers ``/output-match``, and runs no node code. A
    refusal is answered with its status, code and words.
    """
    import traceback as _tb

    from utk_curio.sandbox import reads

    body = request.get_json(silent=True)
    asked = body.get('network') if isinstance(body, dict) else None
    if not isinstance(asked, dict) or not body.get('file_path'):
        abort(400, "file_path and network are required")
    data_type = str(body.get('dataType') or '')
    file_path = _node_input(body['file_path'], data_type)
    named = file_path if isinstance(file_path, str) else ', '.join(
        str(ref['path']) for ref in file_path if isinstance(ref, dict) and ref.get('path')
    )
    saved_paths = _saved_as_their_files_say(body.get('saved_paths'))
    try:
        result = _read(
            "map.network",
            [reads.node_input(file_path, data_type, session_id=_read_session(), saved_paths=saved_paths)],
            {**asked, "slots": parse_slots(body.get('input_slots')), "dataType": data_type},
            _read_isolation(),
        )
    except reads.ReadRefused as refused:
        return jsonify({
            'error': refused.code,
            'message': str(refused),
            'meta': refused.meta,
            'fileName': named,
        }), refused.status
    except KeyError:
        return jsonify({
            'error': 'not-found',
            'message': f'no stored output {named}',
            'fileName': named,
        }), 404
    except reads.ReadStopped as stopped:
        return _read_stopped(stopped, '/network', named)
    except Exception as e:
        print(f"[sandbox /network] failed  fileName={named}\n"
              f"{_tb.format_exc()}", file=sys.__stderr__, flush=True)
        return jsonify({
            'error': type(e).__name__,
            'message': str(e),
            'fileName': named,
        }), 500
    return _streamed(result, reads.NETWORK_FILE, mimetype=app.json.mimetype)


@app.route('/output-file', methods=['GET'])
@require_sandbox_token
@holds_duckdb
def get_output_file():
    """The file an output names, to download: a Data Export node's.

    The output is read by its artifact id under the read's session
    (:func:`_read_session`), as ``/get`` reads one. It must be text naming a
    file in the folder of the run that
    made it, or a path inside that folder once every link on the way is
    followed (``util/output_files.named_file``). The file is sent under its
    own name, in ``Content-Disposition``; a refusal is JSON with its reason.
    """
    import mimetypes

    from flask import send_file

    from utk_curio.sandbox.util.output_files import OutputFileRefused, named_file

    art_id = request.args.get('fileName')
    if not art_id:
        abort(400, "fileName is required")
    session_id = _read_session()
    try:
        path = named_file(art_id, session_id)
    except OutputFileRefused as refused:
        return jsonify({
            'error': refused.code,
            'message': str(refused),
            'fileName': art_id,
        }), refused.status
    return send_file(
        path,
        mimetype=mimetypes.guess_type(path.name)[0] or 'application/octet-stream',
        as_attachment=True,
        download_name=path.name,
    )


def _reply_when_run(route, node_type, run, key=None):
    """Answer a node run at once and keep the connection busy while it waits
    for its place (#889, ``sandbox/run_place.py``). The run holds the DuckDB
    connection itself, as ``holds_duckdb`` would: the route returns first.
    *key*, when its request names one, is what ``/stop`` ends it by."""
    return Response(
        run_place.reply_when_run(run, _json_body, route=route, node_type=str(node_type), key=key),
        mimetype='application/json',
    )


def _stop_key(value):
    """*value* when it is a key a run can be stopped by, as the backend makes
    one (``execution/run_stop.py``): 32 lowercase hexadecimal digits. None for
    any other value."""
    return value if isinstance(value, str) and re.fullmatch(r'[0-9a-f]{32}', value) else None


def _json_body(result):
    """The bytes ``jsonify`` has always sent for a run's result."""
    with app.app_context():
        return jsonify(result).get_data()


def _node_input(file_path, data_type):
    """A run's input as the runners take it. A bundled input (``dataType:
    'outputs'``) the request carries as a list is that list, which no runner
    then parses as text; any other input is its text, as it always was."""
    if str(data_type) == 'outputs' and isinstance(file_path, list):
        return file_path
    return str(file_path)


def _output_session():
    """``{"output_session": <a kept session>}`` when the request names the
    kept session its output is tagged with, apart from the session it reads
    its input in (``node_exec._kept_run``), else nothing."""
    from utk_curio.common.kept_sessions import is_kept_session

    named = request.json.get('output_session')
    return {'output_session': named} if is_kept_session(named) else {}


@app.route('/exec', methods=['POST'])
@require_sandbox_token
def exec():
    import sys

    if request.json.get('code') is None:
        abort(400, "Code was not included in the post request")

    code       = request.json['code']
    file_path  = request.json['file_path']
    node_type  = request.json['nodeType']
    data_type  = request.json['dataType']
    session_id = request.json.get('session_id') or None
    # The session a node's top-level imports are remembered under, for the
    # nodes after it (#158): the caller's, while its artifacts may be tagged
    # with a kept run's session of their own.
    imports_session = request.json.get('imports_session')
    if not isinstance(imports_session, str) or not imports_session:
        imports_session = session_id
    output_session = _output_session()
    # The wired circles, in circle order: which input_k each value is.
    input_slots = parse_slots(request.json.get('input_slots'))
    save_dataset = request.json.get('save_dataset', True)
    if isinstance(save_dataset, str):
        save_dataset = save_dataset.strip().lower() not in ('0', 'false', 'no', 'off')
    # {datasetId: absolutePath} resolved by the backend for the code's
    # curio_load_data / curio_data_path calls, and {datasetId: {"format",
    # "layerType"}}: how curio_load_data reads each of those datasets, from
    # the backend's catalog, with an entry for each layer group naming its
    # layers. Defensive re-shaping mirrors the backend's MAX_EXEC_DATASET_IDS
    # cap, past which only a group's layers go (catalog_helpers.dataset_refs).
    dataset_paths, dataset_formats = dataset_refs(
        request.json.get('dataset_paths'), request.json.get('dataset_formats'),
    )
    # Isolated mode gives each user their own work directory, so a node's
    # relative reads and writes land somewhere that persists and belongs to
    # them. The backend is the only component that knows who is logged in; it
    # sends the storage key, not a name.
    user_key = request.json.get('user_key') or None
    # The other accounts whose node libraries an isolated run reads after the
    # user's own: the dataflow owner's, for a run of an editor she invited.
    # Shaped where they are used (supervisor.library_keys).
    library_keys = request.json.get('library_keys') or None
    # Those of all these accounts whose files a run opens, on both paths.
    accounts_read = own_files.accounts_of(user_key, library_keys)
    # A run of the shared guest account that is a hosted guest's, as the
    # backend alone decides (exec_collections.visitors_run): the isolated path
    # runs it as the hosted guests' own system account. Only true counts, as
    # for /execJs (accounts.hosted_guests_run).
    visitor = _hosted_guests_run(user_key)
    # dev/116: {name: value} for the code's curio_secret("<name>") calls,
    # resolved by the backend from the user's connection keys. Injected as a
    # callable in both execution modes; never an env var, never staged, never
    # logged.
    secrets = shape_secrets(request.json.get('secrets'))
    # {datasetId: {root|objects, kind}} for the code's curio_load_collection("<id>")
    # calls, and the user's media directory for the files a node derives.
    # Resolved and containment-checked by the backend, like dataset_paths. A
    # bucket read in place through its mount has the mount's folder as its
    # root and a tail before each relpath, or why its mount is down
    # (unavailable). The isolated path hands the entries to the child as they are.
    collections = shape_collections(request.json.get('collections'))
    media_dir = request.json.get('media_dir') or None
    # {datasetId: {"store", "calls"}}: the map tiles of the code's
    # curio_load_tiles calls, which the backend read there and downloaded. Files
    # are linked by what this names, so another shape is refused, not re-shaped.
    tiles = request.json.get('tiles')
    try:
        tiles = tile_refs(tiles)
    except ValueError as wrong:
        abort(400, str(wrong))
    # {digest: {"answer", "document", "files"}}: what servers have of the runs of
    # the setups the code's curio_load_runs calls name. Checked as an answer is,
    # and refused whole, since files are linked by it.
    try:
        runs = server_runs.handed(request.json.get('server_runs') or {})
    except server_runs.Unreadable:
        abort(400, "server_runs is not what a run's request holds")
    # {modelId: folder} for the code's curio_load_model("<id>") calls, resolved by
    # the backend from the account's Model Catalog, like dataset_paths.
    models = request.json.get('models') or {}
    if not isinstance(models, dict):
        models = {}
    models = {str(key): str(value) for key, value in list(models.items())[:8] if value}
    # {modelId: folder} for the models among those whose weights a fetch
    # names, kept under --model-weights-dir: absolute, and read where they
    # are on both paths, never staged.
    model_weights = request.json.get('model_weights') or {}
    if not isinstance(model_weights, dict):
        model_weights = {}
    model_weights = {
        str(key): str(value) for key, value in model_weights.items()
        if str(key) in models and isinstance(value, str) and os.path.isabs(value)
    }
    # {"root", "names"}: the modules the node's package ships beside its
    # templates, from the user's package store (#468). Both paths stage them
    # into a folder of the run's own and make them importable for the run.
    package_modules = package_modules_util.shape(request.json.get('package_modules'))
    # The rules of the document the node holds, a JSON Schema from its
    # package, when a function of that package takes it: the run checks it by
    # them (util/documents.py). None for every other node.
    document_rules = request.json.get('document_rules')
    if not isinstance(document_rules, dict):
        document_rules = None
    # {name: {path or session, dataType}}: the inputs that are saved outputs of
    # the run's dataflow, with the file its owner's store holds, or outputs its
    # runs kept, with the kept session that made them, resolved by the backend
    # like dataset_paths. Read so when the store has no row for them that this
    # session may read.
    saved_paths = shape_saved_paths(request.json.get('saved_paths'))
    # The key /stop ends the run by, for a run that can be stopped.
    stop_key = _stop_key(request.json.get('stop_key'))
    launch_dir = os.environ.get('CURIO_LAUNCH_CWD', os.getcwd())

    print(f"[sandbox /exec] received  node={node_type}", file=sys.__stderr__, flush=True)
    try:
        isolated = _isolated_runner()
    except RunnerUnavailable as refused:
        # Nothing ran, so nothing is counted.
        print(f"[sandbox /exec] refused  node={node_type}: {refused}", file=sys.__stderr__, flush=True)
        return jsonify(_refused_run(str(refused)))
    if isolated is None:
        metrics.record_dispatch(False)

    def run():
        if isolated is not None:
            run_isolated, config = isolated
            if not _restart_the_zygote_if_it_died():
                # Refused as a run whose runner did not start, and not counted.
                print(f"[sandbox /exec] refused  node={node_type}: the execution zygote did not start again",
                      file=sys.__stderr__, flush=True)
                return _refused_run(RUNNER_UNAVAILABLE)
            metrics.record_dispatch(True)
            # launch_dir is passed to both paths in the same position: it is the
            # child's working directory, so node code addressing a file relatively
            # finds it where the in-process path would.
            return run_isolated(
                code, _node_input(file_path, data_type), str(node_type), str(data_type), launch_dir,
                session_id=session_id, save_dataset=bool(save_dataset),
                dataset_paths=dataset_paths, user_key=user_key, config=config,
                secrets=secrets, collections=collections, media_dir=media_dir, models=models,
                dataset_formats=dataset_formats, package_modules=package_modules,
                input_slots=input_slots, saved_paths=saved_paths, imports_session=imports_session,
                **output_session,
                **({"library_keys": library_keys} if library_keys else {}),
                **({"model_weights": model_weights} if model_weights else {}),
                **({"visitor": True} if visitor else {}),
                **({"tiles": tiles} if tiles else {}),
                **({"server_runs": runs} if runs else {}),
                **({"document_rules": document_rules} if document_rules is not None else {}),
            )
        return execute_code(
            code, _node_input(file_path, data_type), str(node_type), str(data_type), launch_dir,
            session_id=session_id, save_dataset=bool(save_dataset),
            dataset_paths=dataset_paths, secrets=secrets, collections=collections, media_dir=media_dir,
            models=models, dataset_formats=dataset_formats, package_modules=package_modules,
            input_slots=input_slots, saved_paths=saved_paths, imports_session=imports_session,
            **output_session,
            **({"accounts": accounts_read} if accounts_read else {}),
            **({"model_weights": model_weights} if model_weights else {}),
            **({"tiles": tiles} if tiles else {}),
            **({"server_runs": runs} if runs else {}),
            **({"document_rules": document_rules} if document_rules is not None else {}),
        )

    return _reply_when_run('/exec', node_type, run, key=stop_key)

@app.route('/execJs', methods=['POST'])
@require_sandbox_token
def exec_js():
    import sys

    if request.json.get('code') is None:
        abort(400, "Code was not included in the post request")

    code       = request.json['code']
    file_path  = request.json['file_path']
    node_type  = request.json['nodeType']
    data_type  = request.json['dataType']
    session_id = request.json.get('session_id') or None
    # The wired circles, in circle order: which input_k each value is.
    input_slots = parse_slots(request.json.get('input_slots'))
    save_dataset = request.json.get('save_dataset', True)
    if isinstance(save_dataset, str):
        save_dataset = save_dataset.strip().lower() not in ('0', 'false', 'no', 'off')
    # As /exec takes them: the inputs that are saved or kept outputs of the
    # run's dataflow, and the session of what it makes.
    saved_paths = shape_saved_paths(request.json.get('saved_paths'))
    output_session = _output_session()
    # As /exec takes them too: the account the run is for, by its storage
    # key, and those whose files it reads for it, the dataflow owner's for
    # a run of an editor she invited. Where each account runs as a system
    # account of its own, Node runs as this one's, and its input is read
    # for it (worker.run_js_script, reads.read).
    user_key = request.json.get('user_key') or None
    library_keys = request.json.get('library_keys') or None
    # And a hosted guest's run, as /exec takes it: Node runs as the hosted
    # guests' own system account, and its input is read for it.
    visitor = _hosted_guests_run(user_key)
    # The key /stop ends the run by, as /exec takes it.
    stop_key = _stop_key(request.json.get('stop_key'))
    launch_dir = os.environ.get('CURIO_LAUNCH_CWD', os.getcwd())

    print(f"[sandbox /execJs] received  node={node_type}", file=sys.__stderr__, flush=True)
    # JS has no isolated path at all, so this is always an in-process dispatch.
    metrics.record_dispatch(False)

    def run():
        # An input that holds a raster, a bundle, a geo table or a node's
        # JSON is prepared whole in a process of its own when this
        # sandbox's isolation is on (worker._js_inputs_read_in_a_child);
        # any other is read here.
        return execute_js_code(
            code, _node_input(file_path, data_type), str(node_type), str(data_type), launch_dir,
            session_id=session_id, save_dataset=bool(save_dataset), input_slots=input_slots,
            saved_paths=saved_paths, read_isolation=_read_isolation,
            user_key=user_key, library_keys=library_keys, visitor=visitor, **output_session,
        )

    return _reply_when_run('/execJs', node_type, run, key=stop_key)


@app.route('/tool', methods=['POST'])
@require_sandbox_token
def call_a_tool():
    """A call of a tool a node package defines for Curio's agents
    (``util/tool_calls.py``). The body's ``tool`` says which function of which
    module it calls, with what, and what it takes of the node's input the body
    names as ``/exec``'s does (``file_path``, ``dataType``, ``input_slots``,
    ``session_id`` and ``saved_paths``, a saved file read as the kind its
    first bytes say). ``package_modules``, ``user_key``, ``library_keys`` and
    ``visitor`` are ``/exec``'s too: the package's code runs as a node's code
    of that account does. ``files_of`` names the other accounts whose files it
    opens, those whose runs derived files that the rows it reads name.

    The reply is ``/exec``'s, kept busy while the call waits for its place,
    then ``{"answer", "read"}``, or ``{"refused": {"status", "code",
    "message", "meta"}}``."""
    from utk_curio.sandbox import reads

    body = request.get_json(silent=True)
    call = body.get('tool') if isinstance(body, dict) else None
    if not isinstance(call, dict) or not body.get('file_path') or not all(
            isinstance(call.get(name), str) for name in ('module', 'function', 'takes')):
        abort(400, "file_path and tool are required")
    data_type, user_key = str(body.get('dataType') or ''), body.get('user_key') or None
    library_keys, files_of = body.get('library_keys') or [], body.get('files_of') or []
    visitor, launch_dir = _hosted_guests_run(user_key), os.environ.get('CURIO_LAUNCH_CWD', os.getcwd())
    file_path = _node_input(body['file_path'], data_type)
    staged = {
        "input_slots": parse_slots(body.get('input_slots')), "session_id": body.get('session_id') or None,
        "saved_paths": _saved_as_their_files_say(body.get('saved_paths')),
        "package_modules": package_modules_util.shape(body.get('package_modules')),
    }

    def run():
        try:
            isolation = _read_isolation()
            if isolation is None:
                return execute_tool(
                    call, file_path, data_type, launch_dir,
                    accounts=own_files.accounts_of(user_key, [*library_keys, *files_of]), **staged)
            from utk_curio.sandbox.isolation import runner

            return runner.execute_tool(
                call, file_path, data_type, launch_dir, config=isolation, user_key=user_key,
                library_keys=library_keys, files_of=files_of, visitor=visitor, **staged)
        except reads.ReadRefused as refused:
            print(f"[sandbox /tool] refused  {refused.code}", file=sys.__stderr__, flush=True)
            return {'refused': {
                'status': refused.status, 'code': refused.code, 'message': str(refused), 'meta': refused.meta}}

    return _reply_when_run('/tool', f"{call['module']}:{call['function']}", run)


def _saved_as_their_files_say(saved_paths):
    """The body's *saved_paths*, each saved file read as the kind its first
    bytes say (``parsers.saved_output_kind``), whatever the body names."""
    return {
        name: {**saved, 'dataType': saved_output_kind(saved['path'])} if saved.get('path') else saved
        for name, saved in shape_saved_paths(saved_paths).items()
    }


@app.route('/stop', methods=['POST'])
@require_sandbox_token
def stop_the_runs():
    """End every run the backend sent under one key, the ``stop_key`` of its
    ``/exec`` or ``/execJs`` request: body ``{key}``. A Python node already
    running in this process, with isolation off, goes on to its end.

    Answers ``{"stopped": <count>}``, how many runs this call stopped, at
    once: each run's own reply says when it has ended (``run_place.stop``). A
    key no run goes under stops none now, and a run that comes under it in the
    next 10 minutes (``run_place.STOPPED_KEY_SECONDS``) never starts its code.
    Anything that is no key is refused, 400."""
    body = request.get_json(silent=True)
    key = _stop_key(body.get('key')) if isinstance(body, dict) else None
    if key is None:
        return jsonify({'error': 'bad-key', 'message': 'a stop names the key of its runs'}), 400
    return jsonify({'stopped': run_place.stop(key)})


def _hosted_guests_run(user_key) -> bool:
    """Whether the run the request in hand asks for is a hosted guest's,
    by the one rule ``/exec`` and ``/execJs`` follow
    (``accounts.hosted_guests_run``): its body's ``visitor``, exactly true,
    on a run of the shared guest account, *user_key*."""
    from utk_curio.sandbox.isolation import accounts

    return accounts.hosted_guests_run(request.json.get('visitor'), user_key)


#: The reads the backend asks this sandbox for (``backend/app/reads.py``).
BACKEND_READS = frozenset({
    "dataset.extent", "bundle.zip", "geo.preview", "json.preview", "geojson.preview", "parquet.first_rows",
    "geo.geojson", "import.gpkg", "import.osm_pbf", "import.shapefile", "discovery.combine", "discovery.area",
    "dataset.count", "media.refs", "carry.paths",
    "discovery.osm_layer", "discovery.gtfs", "discovery.metadata", "discovery.json_lines",
    "discovery.parquet_footer", "discovery.parquet_rows",
})
#: The reads the backend asks this sandbox for of files it takes open, each
#: named by its path and the folder it is opened below (:func:`_named_file`):
#: the picture of a collection's file, a page's thumbnail and the larger one
#: an agent sees, and what a collection's files say of themselves.
HELD_READS = frozenset({"media.thumbnail", "media.picture", "collection.probe"})
#: The header ``/read`` sends a read's answer in, as JSON, when it answers
#: with the file the read wrote.
READ_ANSWER_HEADER = "X-Curio-Read"


@app.route('/read', methods=['POST'])
@require_sandbox_token
def read_for_the_backend():
    """A read the backend asks for (``backend/app/reads.py``): ``{kind,
    files: [{path}], options}``, a kind of :data:`BACKEND_READS` of the
    files at those paths, made in a process of its own when this sandbox's
    isolation is on, else in this one (``reads.read``).

    Answers ``{json}``, the read's answer, or the file the read wrote,
    streamed, with its answer in the ``X-Curio-Read`` header, which holds at
    most ``reads.MAX_ANSWER_BESIDE_A_FILE`` bytes of it: a longer one is
    refused, 400 ``too-large``, and the file is not sent
    (``reads.answer_beside_a_file``). A read that
    answered with a refusal is answered with its status and ``{error,
    message, meta}``; one that ended without a result, 500 ``read-failed``,
    or ``read-stopped`` when its process was stopped. A file outside
    the folders a read is made from, or named by a link, is refused, 403,
    and nothing is read; a file that passes is read at the path its check
    found, its folder's links followed (``reads.file_the_backend_names``).

    A read of :data:`HELD_READS` names each file by its path and ``beneath``,
    the folder it is opened below: the file is opened once, without following
    a link, and handed to the read (:func:`_named_file`).
    """
    from utk_curio.sandbox import reads

    body = request.get_json(silent=True)
    kind = body.get('kind') if isinstance(body, dict) else None
    if kind not in BACKEND_READS | HELD_READS:
        return jsonify({'error': 'unknown-read', 'message': f'there is no read of the kind {kind!r}', 'meta': None}), 400
    files, options = body.get('files'), body.get('options') or {}
    if (not isinstance(files, list) or not isinstance(options, dict) or not all(
            isinstance(entry, dict) and isinstance(entry.get('path'), str) and entry['path'] for entry in files)):
        return jsonify({
            'error': 'bad-read', 'message': 'a read names its files by their paths, and its options as an object',
            'meta': None,
        }), 400
    try:
        named = [_named_file(kind, entry) for entry in files]
        result = _read(kind, named, options, _read_isolation())
    except reads.ReadRefused as refused:
        return jsonify({'error': refused.code, 'message': str(refused), 'meta': refused.meta}), refused.status
    except reads.ReadFailed as failed:
        stopped = isinstance(failed, reads.ReadStopped)
        return jsonify({'error': 'read-stopped' if stopped else 'read-failed', 'message': str(failed), 'meta': None}), 500
    except Exception as e:  # noqa: BLE001 - the backend is told what failed
        import traceback as _tb

        print(f"[sandbox /read] failed  kind={kind}\n{_tb.format_exc()}", file=sys.__stderr__, flush=True)
        return jsonify({'error': type(e).__name__, 'message': str(e), 'meta': None}), 500
    if not result.files:
        result.close()
        return jsonify({'json': result.json})
    name = result.files[0]
    try:
        answer = reads.answer_beside_a_file(result.json)
    except reads.ReadRefused as refused:
        result.close()
        return jsonify({'error': refused.code, 'message': str(refused), 'meta': refused.meta}), refused.status
    return _streamed(result, name, mimetype=result.media_type(name), headers={READ_ANSWER_HEADER: answer})


def _named_file(kind, entry):
    """The input of the read *kind* that the backend names by *entry*: for a
    read of :data:`HELD_READS`, the file at its ``path``, taken open below
    the folder its ``beneath`` names (``reads.held_file``); for any other,
    the file at its ``path`` once its check passes
    (``reads.file_the_backend_names``). An entry that names the other way is
    refused, 400."""
    from utk_curio.sandbox import reads

    beneath = entry.get('beneath')
    if kind in HELD_READS:
        if not isinstance(beneath, str) or not beneath:
            raise reads.ReadRefused(400, 'bad-read', 'this read names the folder each of its files is opened below')
        return reads.held_file(entry['path'], beneath)
    if beneath is not None:
        raise reads.ReadRefused(400, 'bad-read', 'this read names its files by their paths alone')
    return reads.file_the_backend_names(entry['path'])


@app.route('/map-tiles/open', methods=['POST'])
@require_sandbox_token
def open_map_tiles():
    """Open the output ``fileName`` names, its ``part`` when it has several,
    from its saved output's file (``savedPath``) first, as a source of map
    tiles, under the session and for the account the request names, as
    ``/raster`` reads one (``map_tiles.opened``). Answers ``{state, key,
    ...}``: 200 ``ready``, whose ``oneFile`` says it is a raster of one file
    alone, or 202 ``preparing`` at once, while it is made ready in the
    background. A table of raster files is answered with its
    ``collections`` alone, until the backend asks again with where their files
    are (``collections``, ``indexes`` and ``opensAs``). The store's connection
    is held only while the output is opened."""
    from utk_curio.sandbox.app import map_tiles

    who = _read_for()

    def opened():
        answer, status = map_tiles.opened(
            request.get_json(silent=True), session_id=_read_session(), account=who["user_key"],
            owners=who["library_keys"],
        )
        return jsonify(answer), status

    return _map_tiles_answer(opened)


@app.route('/map-tiles/tile', methods=['GET'])
@require_sandbox_token
def map_tile():
    """The map tile ``z``, ``x``, ``y`` of the source whose key the request's
    ``map_tiles.KEY_HEADER`` holds, a WebP (``map_tiles.tile``). The caller's
    address is in ``map_tiles.ADDRESS_HEADER``, as a digest, and
    ``map_tiles.VISITOR_HEADER`` says it is a dashboard's visitor or a hosted
    guest. The key is in no URL, no header of the answer and no line of the
    log."""
    from utk_curio.common import map_tiles as shared
    from utk_curio.sandbox.app import map_tiles

    try:
        z, x, y = (int(request.args.get(name, '')) for name in ('z', 'x', 'y'))
    except ValueError:
        return jsonify({'error': 'bad-request', 'message': 'z, x and y are whole numbers'}), 400

    def drawn():
        picture = map_tiles.tile(
            request.headers.get(shared.KEY_HEADER, ''), z, x, y,
            address=request.headers.get(shared.ADDRESS_HEADER, ''),
            visitor=request.headers.get(shared.VISITOR_HEADER) == '1',
        )
        return Response(picture, mimetype=shared.TILE_TYPE)

    return _map_tiles_answer(drawn)


def _map_tiles_answer(answer):
    """What a map tile route answers: what *answer* makes; its refusal, with its
    status and ``{error, message}``; or 503 for anything else that stopped it,
    which the log names, without the source's key."""
    import traceback as _tb

    from utk_curio.sandbox import reads
    from utk_curio.sandbox.util.map_tile_store import without_keys

    try:
        return answer()
    except reads.ReadRefused as refused:
        return jsonify({'error': refused.code, 'message': str(refused)}), refused.status
    except ReadInAChild:
        raise
    except Exception:  # noqa: BLE001 - the map is told that it cannot be read now
        print(f"[sandbox {request.path}] failed\n{without_keys(_tb.format_exc())}", file=sys.__stderr__, flush=True)
        return jsonify({'error': 'unavailable', 'message': 'it cannot be read now; try again in a moment'}), 503


def _no_read_made_here(view):
    """*view*, answering 500 when it reaches a read that this sandbox makes
    only in a process of its own (``geo_open.ReadInAChild``) rather than
    through one: the read is not made, and the log names the route."""
    @wraps(view)
    def answered(*args, **kwargs):
        try:
            return view(*args, **kwargs)
        except ReadInAChild as missed:
            print(f"[sandbox {request.path}] not read here: {missed}", file=sys.__stderr__, flush=True)
            return jsonify({'error': 'read-in-a-child', 'message': str(missed)}), 500

    return answered


# Every route above: a read one of them makes in this process, where this
# sandbox reads only in processes of their own, fails instead.
for _endpoint, _view in list(app.view_functions.items()):
    app.view_functions[_endpoint] = _no_read_made_here(_view)

