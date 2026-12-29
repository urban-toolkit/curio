import contextlib
from pathlib import PurePosixPath

from flask import request, abort, jsonify, g, Response, current_app

import requests

from utk_curio.backend.app.execution import node_exec, play_progress, run_starter
from utk_curio.backend.app.execution.sandbox_client import (
    SANDBOX_STORE_TIMEOUT,
    SandboxTransportError,
    sandbox_request,
)

ARROW_IPC_MIME = "application/vnd.apache.arrow.stream"

# The header a client sends to say it can decode WKB geometry. The sandbox
# gates geodataframes on it (sandbox/app/api.py); this process only has to
# pass it through, and must, or the gate never opens.
GEOMETRY_ACCEPT_HEADER = "X-Curio-Accept-Geometry"


# Per-route timeouts for backend -> sandbox bridge calls (in seconds). A node
# run's own deadline is node_exec.SANDBOX_EXEC_TIMEOUT.
SANDBOX_GET_TIMEOUT      = 300  # /get (full artifact JSON)
SANDBOX_PREVIEW_TIMEOUT  = 60   # /get-preview (always small by definition)
SANDBOX_RASTER_TIMEOUT   = 120  # /raster (a GeoTIFF an Autark map can hold)
SANDBOX_RASTER_PICTURE_TIMEOUT = 120  # /raster-picture (the picture of a raster an agent sees)
SANDBOX_OUTPUT_FILE_TIMEOUT = 300  # /output-file (a file a node wrote, to download)
# /version is a cached constant on the sandbox side, and the version badge is
# waiting on it, so it gets a short deadline rather than a generous one.
SANDBOX_VERSION_TIMEOUT  = 5


def _sandbox_call(method: str, path: str, *, label: str, timeout: int, **kwargs):
    """:func:`sandbox_request` for a route: a transport failure becomes the
    Flask ``(jsonify(...), status)`` tuple the browser reads, instead of an
    exception.

    Returns either:
      - `requests.Response` on success
      - `(flask_response, status_code)` tuple on transport-level failure
    """
    try:
        return sandbox_request(method, path, label=label, timeout=timeout, **kwargs)
    except SandboxTransportError as e:
        return jsonify(e.payload), e.status


#: Chunk size for relaying a sandbox reply to the browser.
RELAY_CHUNK_BYTES = 64 * 1024

#: The reply headers a relay passes on besides the ``X-Curio-*`` ones: the
#: name a downloaded file is saved under (``/output-file``).
RELAYED_HEADERS = frozenset({"content-disposition"})


def _relay_sandbox_reply(resp, *, label, file_name, t0, error_prefix=None):
    """Pass a sandbox ``/get`` reply to the browser as it arrives (#408).

    The backend only relays artifacts, so it has no reason to hold one. It used
    to: the JSON path parsed the whole body and encoded it again (a 17 MB
    GeoJSON body peaked at 120 MB of Python objects here), and the Arrow path
    read the whole stream before sending a byte. With every output of a run
    fetched at once, those copies sat on top of the sandbox's own.

    ``resp`` must come from a ``stream=True`` call. ``error_prefix`` set means a
    non-2xx reply becomes ``"<prefix>: <reason>"`` with a 500, which is what the
    JSON routes have always answered: a refusal's own words
    (:data:`RELAYED_REFUSALS`), else the reply's status in words, as ``404
    Client Error``. The reply's status line, which names the address and what
    the sandbox was asked, goes to this process's log alone. Unset, the
    sandbox's status and body pass through, which is what the Arrow client
    reads (415 means "ask for JSON").
    """
    if error_prefix is not None and not resp.ok:
        refusal = failure = None
        try:
            refusal = _refusal_in(resp)
            if refusal is None:
                resp.raise_for_status()
        except Exception as e:  # noqa: BLE001 - logged below; the answer is the status
            failure = e
        finally:
            resp.close()
        if refusal is not None:
            return f'{error_prefix}: {refusal}', 500
        status = resp.status_code
        print(f"[{label}] id={file_name} failed status={status} url={getattr(resp, 'url', '')} "
              f"error={failure}", flush=True)
        return f"{error_prefix}: {status} {'Client' if status < 500 else 'Server'} Error", 500

    forwarded = {
        k: v for k, v in resp.headers.items()
        if k.startswith("X-Curio-") or k.lower() in RELAYED_HEADERS
    }

    def body():
        sent = 0
        try:
            for chunk in resp.iter_content(chunk_size=RELAY_CHUNK_BYTES):
                if chunk:
                    sent += len(chunk)
                    yield chunk
        finally:
            resp.close()
            print(f"[{label}] id={file_name} took={time.perf_counter()-t0:.4f}s "
                  f"bytes={sent}", flush=True)

    return Response(
        body(),
        status=resp.status_code,
        mimetype=resp.headers.get("Content-Type", "application/octet-stream"),
        headers=forwarded,
    )


#: The refusals of a read whose words ``/get`` and ``/get-preview`` answer,
#: by their status and code (``sandbox/app/api.py``): the sandbox could not
#: run code, a dict or list output's JSON holds more than the sandbox reads
#: or cannot be decompressed (``parsers._held_json``), or the read's process
#: was stopped, over its memory budget among others (``reads.ReadStopped``).
RELAYED_REFUSALS = frozenset({
    (503, 'runner-unavailable'), (400, 'too-large'), (500, 'unreadable'), (500, 'read-stopped'),
})


def _refusal_in(resp):
    """The message of a read the sandbox refused in the words its user reads
    (:data:`RELAYED_REFUSALS`), which says why; None for any other reply."""
    if resp.status_code not in {refusal[0] for refusal in RELAYED_REFUSALS}:
        return None
    try:
        body = resp.json()
    except ValueError:
        # Not the refusal's JSON: the reply's status says what failed.
        return None
    if not isinstance(body, dict) or (resp.status_code, body.get('error')) not in RELAYED_REFUSALS:
        return None
    return str(body.get('message') or '') or None


from utk_curio.backend.app.users.dependencies import require_auth, get_current_token
from utk_curio.backend.app.projects.repositories import NotFoundError
import os
import time

# The Flask app
from utk_curio.backend.app.api import bp


@bp.route('/')
def root():
    abort(403)

@bp.route('/live')
def live():
    return 'Backend is live.'

@bp.route('/version')
def version():
    """Version, plus how node code is actually being executed.

    The isolation mode comes from the sandbox rather than from this process's
    own environment: the sandbox is where the requested mode is resolved
    against what the platform can actually do, so `CURIO_ISOLATION` here would
    report an intention, not a fact. Degrades to 'unknown' rather than failing
    -- the version badge must still render when the sandbox is slow or down.

    Both fields are passed through, because the resolved mode alone can
    overstate the boundary. The zygote is started lazily on the first node
    execution. On a local launch a spawn that fails degrades to in-process for
    the life of the sandbox process without changing what `isolation` reports;
    a hosted sandbox refuses its runs instead and reports `pending` until a
    start succeeds. `isolation_active` is what the sandbox actually did. The
    badge needs both to avoid claiming a confinement that is not there.

    `memory_limit` is the limit isolated nodes run under: `cgroup`,
    `address space`, or `none` where they run in the sandbox's process.
    """
    from utk_curio import __version__

    isolation = 'unknown'
    isolation_active = 'unknown'
    memory_limit = 'unknown'
    with contextlib.suppress(SandboxTransportError, requests.RequestException, ValueError):
        response = sandbox_request(
            'get', '/version',
            label='/version', timeout=SANDBOX_VERSION_TIMEOUT,
        )
        if response.status_code == 200:
            payload = response.json()
            isolation = payload.get('isolation', 'unknown')
            # An older sandbox does not send this. 'unknown' rather than 'off':
            # the badge only downgrades on an explicit 'off', so a missing
            # field must not be read as evidence of a failed zygote.
            isolation_active = payload.get('isolation_active', 'unknown')
            memory_limit = payload.get('memory_limit', 'unknown')

    return jsonify({
        'version': __version__,
        'isolation': isolation,
        'isolation_active': isolation_active,
        'memory_limit': memory_limit,
    })


#: The example data the shipped dataflows read: the Autark examples' ``.osm.pbf``
#: extracts, which their grammar fetches through ``/file/``, and the files their
#: Python nodes open by the same path (``sandbox/util/user_code.py``).
EXAMPLE_DATA = PurePosixPath('docs', 'examples', 'data')


@bp.route('/file/<path:filename>', methods=['GET'])
def serve_launch_cwd_file(filename: str):
    """Serve a file by its path *relative to CURIO_LAUNCH_CWD* so browser-side
    nodes (e.g. autk-grammar) can fetch binary assets (PBF, GeoTIFF, …) the
    same way Python sandbox nodes read them from disk - one shared root, one
    relative-path convention:
      Python node:   rasterio.open('my-data/file.tif')
      Grammar spec:  pbfFileUrl: 'my-data/file.pbf'

    ``.pbf`` is not a Data Catalog format, and every ``/api/datasets/*``
    route requires auth while this one does not.

    The frontend prepends ``BACKEND_URL`` + ``/file/`` to the relative path at
    run time (see resolveDataSourceUrls in autkGrammarBehavior.tsx).

    The route is unauthenticated, and the launch directory also holds Curio's
    own state: the SQLite database, the per-user stores under ``.curio/``,
    the dataset hub, and ``.env``. None of that is data a node reads by
    relative path, so :func:`_is_private_path` refuses it with the same 404 a
    missing file gets.

    A path that leaves the launch folder as written answers 403, and one with
    a hidden name 404, before any folder on it is read. Then its real path,
    every link on it followed, is checked, and the file sent is the one at
    that real path, never *filename* read again: a folder on *filename* that
    changes after the checks changes nothing sent. A path that ends with
    ``/`` names a folder, and answers 404.

    Two folders are Curio's own, and are served from where Curio keeps them
    (``utk_curio/shipped.py``), whatever folder Curio was started from:
    ``vendor/duckdb-extensions/``, its copy of DuckDB's extensions, which the
    browser's duckdb worker asks for, and ``docs/examples/data/``, the
    example data the shipped dataflows read (:data:`EXAMPLE_DATA`). Where
    node code runs isolated, in its account's own work folder, those are the
    only files it opens by a relative path, and the route serves them alone.
    """
    from flask import send_file, send_from_directory
    from werkzeug.security import safe_join as werkzeug_safe_join

    from utk_curio import shipped
    from utk_curio.backend.app.common.safe_paths import PathTraversalError, safe_join
    from utk_curio.backend.app.discovery.infrastructure.media_dirs import isolation_on
    from utk_curio.sandbox.util import node_runtime

    parts = [p for p in filename.split('/') if p]
    for folder in (node_runtime.DUCKDB_EXTENSIONS, EXAMPLE_DATA):
        if tuple(parts[:len(folder.parts)]) == folder.parts:
            rest = parts[len(folder.parts):]
            if any(part.startswith('.') for part in rest):
                abort(404)
            return send_from_directory(shipped.path(folder, node_runtime.REPO_ROOT), '/'.join(rest))
    if isolation_on() or filename.endswith('/'):
        abort(404)

    launch_cwd = os.environ.get('CURIO_LAUNCH_CWD', os.getcwd())
    # Werkzeug's own join refuses a path that leaves the launch folder as
    # written, an absolute path and another separator, reading nothing.
    if werkzeug_safe_join(launch_cwd, filename) is None:
        abort(403)
    if any(part.startswith('.') for part in parts):
        abort(404)
    # ``filename`` is a multi-segment relative path (e.g. my-data/x.pbf).
    # Use validate=False (like /get) so the containment guard alone runs: real data
    # filenames routinely contain spaces or leading '_'/'-' that the per-segment
    # charset would reject, and is_within already prevents escaping CURIO_LAUNCH_CWD.
    try:
        resolved = safe_join(launch_cwd, *parts, validate=False)
    except PathTraversalError:
        abort(403)
    if _is_private_path(resolved) or not resolved.is_file():
        abort(404)
    # The name and type the response gives stay the ones *filename* names.
    return send_file(resolved, download_name=parts[-1])


def _is_private_path(resolved) -> bool:
    """True when the real path *resolved* is Curio's own rather than user
    data: a hidden name in it below the launch folder (``.env``, ``.curio``,
    ``.git``), or one of Curio's own folders and files
    (``common/own_folders.py``), compared with *resolved* as it is."""
    from pathlib import Path

    from utk_curio.backend.app.common import own_folders
    from utk_curio.backend.app.common.safe_paths import resolve_base

    target = Path(resolved)
    launch = resolve_base(os.environ.get('CURIO_LAUNCH_CWD', os.getcwd()))
    below = target.relative_to(launch).parts if target.is_relative_to(launch) else ()
    return any(part.startswith('.') for part in below) or own_folders.holds(target)

def _read_session(file_name):
    """The session the caller reads *file_name* under on a route that names
    no dataflow (``runs/kept.read_session``)."""
    from utk_curio.backend.app.runs import kept

    return kept.read_session(getattr(g.user, "id", None), file_name, get_current_token())


def signed_in_key():
    """The storage key of the account signed in to the request in hand, as
    its node runs name it (``node_exec.exec_user_key``): the account a read
    it asks for is made for."""
    from utk_curio.backend.app.execution.node_exec import exec_user_key

    return exec_user_key(getattr(g, "user", None))


def signed_in_reader():
    """The account a read the request in hand asks for is made for: the
    account signed in (:func:`signed_in_key`), or, for a hosted guest, the
    hosted guests' own, whose runs made what they read
    (``exec_collections.read_account``)."""
    from utk_curio.backend.app.discovery.application.exec_collections import read_account

    return read_account(signed_in_key())


@bp.route('/get', methods=['GET'])
@require_auth
def get_file():
    file_name = request.args.get('fileName')

    if not file_name:
        return 'No artifact id specified', 400
    return relay_artifact(file_name, _read_session(file_name), account=signed_in_reader())


def _sandbox_read_params(file_name, session_id, saved_path):
    """What the sandbox reads *file_name* by: the store under *session_id*,
    then, when the name is a dataflow's saved output, the file *saved_path*
    its owner's store holds (``projects/services.saved_output_of``)."""
    params = {"fileName": file_name, "sessionId": session_id}
    if saved_path:
        params["savedPath"] = str(saved_path)
    return params


def relay_artifact(file_name, session_id, saved_path=None, *, account=None, owners=()):
    """``/get``: the artifact *file_name*, read by the sandbox under
    *session_id*, as JSON or, when the client asks for it, Arrow. A dashboard
    viewer's read (``runs/viewer_routes.py``) names the session its kept
    output was made in; a dataflow's output route (``projects/routes.py``)
    names the file a saved output is read from. The read is made for the
    account *account*, and for the accounts whose files it reads for it,
    *owners* (``sandbox_client.sandbox_request``)."""
    wants_arrow = request.accept_mimetypes.best == ARROW_IPC_MIME

    t0 = time.perf_counter()
    sandbox_kwargs = {
        'params': _sandbox_read_params(file_name, session_id, saved_path),
        'account': account,
        'owners': owners,
    }
    if wants_arrow:
        sandbox_kwargs['headers'] = {"Accept": ARROW_IPC_MIME}
        # Forward the client's WKB opt-in. Without this the sandbox refuses
        # every geodataframe on the Arrow path and the caller falls back to
        # JSON -- which looks like success, because the data still arrives,
        # while the format that made it worth asking for is never used. The
        # stress harness is the only caller that treats that 415 as an error,
        # which is how it was caught.
        accept_geometry = request.headers.get(GEOMETRY_ACCEPT_HEADER)
        if accept_geometry:
            sandbox_kwargs['headers'][GEOMETRY_ACCEPT_HEADER] = accept_geometry
    resp = _sandbox_call(
        'get', '/get',
        label='/get', timeout=SANDBOX_GET_TIMEOUT, stream=True,
        **sandbox_kwargs,
    )
    if isinstance(resp, tuple):  # transport-level failure (timeout / unreachable)
        return resp

    if wants_arrow:
        return _relay_sandbox_reply(resp, label='/get arrow', file_name=file_name, t0=t0)
    return _relay_sandbox_reply(resp, label='/get', file_name=file_name, t0=t0,
                                error_prefix='Error loading artifact')


@bp.route('/get-preview', methods=['GET'])
@require_auth
def get_file_preview():
    """
    Get first N rows + metadata for DataPool display optimization.
    Similar to /get but truncates the DataFrame/GeoDataFrame before
    converting to JSON, so large artifacts stay cheap to preview.
    """
    file_name = request.args.get('fileName')

    if not file_name:
        return 'No artifact id specified', 400
    return relay_preview(file_name, _read_session(file_name), account=signed_in_reader())


def relay_preview(file_name, session_id, saved_path=None, *, account=None, owners=()):
    """``/get-preview``: the first rows of *file_name*, read under *session_id*
    or from *saved_path*, for *account* and *owners*, as ``relay_artifact``
    reads."""
    max_rows = 100
    t0 = time.perf_counter()
    resp = _sandbox_call(
        'get', '/get',
        label='/get-preview', timeout=SANDBOX_PREVIEW_TIMEOUT, stream=True,
        params={**_sandbox_read_params(file_name, session_id, saved_path), "maxRows": max_rows},
        account=account, owners=owners,
    )
    if isinstance(resp, tuple):
        return resp
    return _relay_sandbox_reply(resp, label='/get-preview', file_name=file_name, t0=t0,
                                error_prefix='Error loading preview')


@bp.route('/raster', methods=['GET'])
@require_auth
def get_raster():
    """A raster artifact as GeoTIFF bytes, for an Autark node to load.

    Asked by artifact id, never by path, and read by the sandbox under the
    session ``/get`` reads under (``_read_session``). The description rides in the
    ``X-Curio-Raster`` header; a raster larger than ``maxCells`` or ``maxSide``
    is a 413 with its size. Statuses and bodies pass through as the sandbox
    gives them, so the node can say why a raster was not drawn.
    """
    file_name = request.args.get('fileName')

    if not file_name:
        return 'No artifact id specified', 400
    return relay_raster(file_name, _read_session(file_name), account=signed_in_reader())


def relay_raster(file_name, session_id, saved_path=None, *, account=None, owners=()):
    """``/raster``: the raster *file_name* as GeoTIFF bytes, read under
    *session_id* or from *saved_path*, for *account* and *owners*, as
    ``relay_artifact`` reads, with the part and size bounds the request asks
    for."""
    params = _sandbox_read_params(file_name, session_id, saved_path)
    for key in ('part', 'maxCells', 'maxSide'):
        value = request.args.get(key)
        if value is not None:
            params[key] = value
    t0 = time.perf_counter()
    resp = _sandbox_call(
        'get', '/raster',
        label='/raster', timeout=SANDBOX_RASTER_TIMEOUT, stream=True,
        params=params, account=account, owners=owners,
    )
    if isinstance(resp, tuple):
        return resp
    return _relay_sandbox_reply(resp, label='/raster', file_name=file_name, t0=t0)


@bp.route('/api/map-tiles', methods=['POST'])
@require_auth
def link_map_tiles():
    """``{fileName, part}``: a link to the map tiles of a raster, or of a
    table of a raster collection's files, on a canvas that has no dataflow yet
    (``projects/map_tiles.linked`` says what it answers). A dataflow's canvas
    asks at ``/api/projects/<id>/map-tiles``."""
    from utk_curio.backend.app.projects import map_tiles

    return map_tiles.linked(
        lambda asked: map_tiles.on_an_unsaved_canvas(g.user, asked, sign_in=get_current_token())
    )


@bp.route('/api/map-tiles/<z>/<x>/<y>', methods=['GET'])
def map_tile(z, x, y):
    """One map tile of a link given on a canvas with no dataflow, opened by
    the link's token alone, ``?t=`` (``projects/map_tiles.tile``)."""
    from utk_curio.backend.app.projects import map_tiles

    return map_tiles.tile(None, z, x, y)


class PictureNotDrawn(Exception):
    """The picture of a raster an agent sees that was not drawn, or that
    this process does not take (:func:`raster_picture`): the status the
    sandbox answered, or this process's own, the words that say why, and
    for a raster larger than its caller's bounds, 413, what the sandbox says
    of it (*meta*, ``X-Curio-Raster``'s fields)."""

    def __init__(self, status: int, message: str, meta: dict | None = None):
        super().__init__(message)
        self.status = status
        self.meta = meta


def raster_picture(file_name, session_id, saved_path=None, *, account, owners=(), part=None, area=None,
                   max_cells: int, max_side: int, picture_side: int, picture_bytes: int):
    """``(picture, meta)``: the picture an agent sees of the raster
    *file_name*, or of its part *part*, a JPEG, and what the sandbox says of
    the raster (``X-Curio-Raster``), read as ``relay_raster`` reads it,
    under *session_id* or from *saved_path*, for *account* and *owners*,
    and drawn in the read's process (``/raster-picture``); with *area*, the
    part of the raster that bounds, drawn as large
    (``sandbox/reads/media.is_area``). A raster of more
    than *max_cells* cells, or with a side longer than *max_side*, is
    refused, 413, with what the sandbox says of it, and nothing is drawn.

    This process decodes none of it: a picture longer than
    *picture_bytes*, by the length its answer gives or as it comes, is
    refused before more of it is read; then one that is not a JPEG, or
    whose header gives more than *picture_side* pixels on a side
    (``media.jpeg_size``). Raises :class:`PictureNotDrawn` with the
    sandbox's status and words, or 503 when the sandbox could not be asked
    or its answer broke off."""
    import json

    from utk_curio.backend.app.discovery.application.media import JPEG_START, jpeg_size
    from utk_curio.sandbox.util.rasters import RASTER_META_HEADER

    params = {**_sandbox_read_params(file_name, session_id, saved_path), "maxCells": max_cells, "maxSide": max_side}
    if part is not None:
        params["part"] = part
    if area is not None:
        params["area"] = ",".join(map(repr, area))
    too_long = PictureNotDrawn(415, f"the raster's picture is larger than {picture_bytes} bytes")
    try:
        resp = sandbox_request(
            'get', '/raster-picture', label='/raster-picture', timeout=SANDBOX_RASTER_PICTURE_TIMEOUT,
            stream=True, params=params, account=account, owners=owners,
        )
    except SandboxTransportError as failed:
        raise PictureNotDrawn(503, f"the raster's picture cannot be drawn now: {failed}") from None
    try:
        if not resp.ok:
            raise _picture_refused(resp)
        length = resp.headers.get("Content-Length")
        if length is not None and (not length.isdigit() or int(length) > picture_bytes):
            raise too_long
        made = bytearray()
        for chunk in resp.iter_content(chunk_size=RELAY_CHUNK_BYTES):
            made += chunk
            if len(made) > picture_bytes:
                raise too_long
        header = resp.headers.get(RASTER_META_HEADER)
    except requests.RequestException:
        raise PictureNotDrawn(503, "the raster's picture cannot be drawn now: the sandbox's answer broke off") from None
    finally:
        resp.close()
    made = bytes(made)
    size = jpeg_size(made)
    if not made.startswith(JPEG_START) or size is None or max(size) > picture_side:
        raise PictureNotDrawn(
            415, f"the raster's picture is no JPEG whose header gives at most {picture_side} pixels on a side",
        )
    try:
        meta = json.loads(header) if header else None
    except ValueError:
        meta = None
    return made, meta if isinstance(meta, dict) else None


def _picture_refused(resp) -> PictureNotDrawn:
    """The sandbox's refusal *resp* of a raster's picture: its status, its
    words and what it says of the raster (``meta``), from its JSON, else
    its status alone."""
    try:
        body = resp.json()
    except ValueError:
        body = None
    body = body if isinstance(body, dict) else {}
    meta = body.get("meta")
    return PictureNotDrawn(
        resp.status_code, str(body.get("message") or f"the raster's picture was not drawn: HTTP {resp.status_code}"),
        meta if isinstance(meta, dict) else None,
    )


@bp.route('/output-file', methods=['GET'])
@require_auth
def get_output_file():
    """The file a node's output names, to download: a Data Export node's.

    Asked by the output's artifact id, never by a path, and read by the
    sandbox under the session ``/get`` reads under (``_read_session``). The
    sandbox serves the file only when it lies in the folder of the run that
    made the output (``sandbox/util/output_files.py``), with the name it is
    saved under in ``Content-Disposition``. Statuses and bodies pass through
    as the sandbox gives them, so the node can say why nothing downloaded.
    """
    file_name = request.args.get('fileName')

    if not file_name:
        return 'No artifact id specified', 400
    return relay_output_file(file_name, _read_session(file_name))


def relay_output_file(file_name, session_id):
    """``/output-file``: the file the output *file_name* names, read under
    *session_id*. A dashboard viewer's read (``runs/viewer_routes.py``) names
    the session its kept output was made in."""
    t0 = time.perf_counter()
    resp = _sandbox_call(
        'get', '/output-file',
        label='/output-file', timeout=SANDBOX_OUTPUT_FILE_TIMEOUT, stream=True,
        params=_sandbox_read_params(file_name, session_id, None),
    )
    if isinstance(resp, tuple):
        return resp
    return _relay_sandbox_reply(resp, label='/output-file', file_name=file_name, t0=t0)


@bp.route('/processPythonCode', methods=['POST'])
@require_auth
def process_python_code():
    body = request.json
    run = node_exec.NodeRun.from_request_json(body, started_by=run_starter.of(g.user))
    try:
        # How far the node's downloads on first use have come, which the page
        # asks while it waits (``/processPythonCode/progress``), under the id
        # it gave the Play.
        with play_progress.kept(get_current_token(), (body or {}).get('progressId')):
            return node_exec.for_the_page(node_exec.execute_python_node(g.user, get_current_token(), run))
    except SandboxTransportError as e:
        return jsonify(e.payload), e.status


@bp.route('/processPythonCode/progress', methods=['GET'])
@require_auth
def process_python_code_progress():
    """How far the downloads on first use of the caller's Play ``?play=<id>``,
    the id it posted the Play with, have come: ``{message, done, total}``,
    an empty message when they say nothing, are over, or the Play is not
    running. Only the sign-in that posted the Play reads it."""
    return jsonify(play_progress.said(get_current_token(), request.args.get('play')))


@bp.route('/storeOutput', methods=['POST'])
@require_auth
def store_output():
    """Keep the rows a node made in the browser as an output, as a run keeps
    its own, under the caller's session, the one their runs are tagged with.

    Request body: ``{"value": {"dataType": "dataframe" | "geodataframe",
    "data": ...}, "nodeType"?: str}``. Answers ``{"output": {path, dataType}}``,
    the reference the node hands on: a Python or JavaScript node reads only a
    stored output, and a save records only those. A value that is not such
    rows is a 400 that says why.
    """
    body = request.get_json(silent=True) or {}
    payload = {"sessionId": get_current_token(), "value": body.get("value")}
    if isinstance(body.get("nodeType"), str):
        payload["nodeType"] = body["nodeType"]
    resp = _sandbox_call(
        'post', '/artifacts/store',
        label='/artifacts/store', timeout=SANDBOX_STORE_TIMEOUT, json=payload,
    )
    if isinstance(resp, tuple):
        return resp
    try:
        answer = resp.json()
    except ValueError:
        answer = {"error": f"The sandbox could not keep the output (HTTP {resp.status_code})."}
    return jsonify(answer), resp.status_code


@bp.route('/nodeRuntime', methods=['POST'])
@require_auth
def report_node_runtime():
    """A node reports its own execution outcome from the BROWSER (memo dev/135).

    ``DEC-052``'s journal had three writers and all three were the sandbox, so a
    Vega-Lite chart, an AUTK map, a Data Pool, a Simple View, a
    Spatial Join and a Data Export — every kind that runs in the client or
    through its own service — left no trace, and every agent reading the journal
    was told ``never-executed`` about a node the user had just watched fail.

    Body: ``{dataflowId, nodeId, status, message?, outputType?, durationMs?,
    code?}``. Deliberately narrow, because this is client-supplied data written
    into a store agents read:

    - the caller's own storage key is used, so a report can only ever touch
      that user's own project directory, and the project must already exist
      (a bogus id is a no-op, never a new directory);
    - a hosted guest's report goes to their own copy of the dataflow
      (``projects/visitor_copies.py``), and nowhere while they have none: the
      dataflow is every guest's, and a render makes no copy;
    - ``status`` is an allowlist and ``message`` is bounded on arrival,
      holding none of the keys a Play of the reported code is handed, its
      escapes and whole pieces read no further than its kept start and the
      longest form of a short key past it;
    - **no artifact path is accepted** — a client cannot mint one, so nothing
      downstream can mistake a reported record for a stored artifact;
    - the response is 204 whether or not the write landed: a render must never
      fail over its journal (``DEC-052``'s own rule).
    """
    from utk_curio.backend.app.execution import runtime_journal
    from utk_curio.backend.app.projects import storage as projects_storage
    from utk_curio.backend.app.projects import visitor_copies
    from utk_curio.backend.app.projects.services import _user_dir_key
    from utk_curio.common import redaction

    body = request.get_json(silent=True) or {}
    node_id = body.get('nodeId')
    dataflow_id = body.get('dataflowId')
    status = body.get('status')
    user = getattr(g, 'user', None)
    if not isinstance(node_id, str) or not node_id.strip():
        return jsonify({'error': "'nodeId' is required"}), 400
    if not isinstance(dataflow_id, str) or not dataflow_id.strip():
        return jsonify({'error': "'dataflowId' is required"}), 400
    if status not in runtime_journal.STATUSES:
        return jsonify({
            'error': f"'status' must be one of {', '.join(runtime_journal.STATUSES)}",
        }), 400
    if user is None:
        return jsonify({'error': 'authentication required'}), 401
    user_key = _user_dir_key(user)
    if visitor_copies.copies_for(user):
        # A hosted guest's record is kept on its own copy, or its own new
        # dataflow, never on a dataflow every guest opens.
        try:
            own = visitor_copies.for_request(user, dataflow_id, make=False)
        except NotFoundError:
            return '', 204
        if not visitor_copies.is_own_copy(visitor_copies.current_sign_in(), own):
            return '', 204
        dataflow_id = own
    try:
        exists = projects_storage.project_dir(user_key, dataflow_id).is_dir()
    except Exception:
        exists = False
    if not exists:
        # An unsaved canvas or an id this user does not own: nothing to journal,
        # and never a directory created on a client's word.
        return '', 204
    try:
        duration = float(body.get('durationMs') or 0)
    except (TypeError, ValueError):
        duration = 0.0
    code = str(body.get('code') or '')
    message = str(body.get('message') or '')
    # What the node showed, which a Play of its code printed: its start,
    # holding none of the keys that Play is handed, the keys the code it
    # reports names, in a form the redactor reads, its escapes and whole
    # pieces read no further than that start and the longest form of a short
    # key past it (``redaction.redact_head``, step 5.37). The look-up marks
    # no key used.
    keys = node_exec.resolve_secrets(code, user, touch=False) if message else None
    runtime_journal.record_browser_execution(
        user_key, dataflow_id, node_id.strip(),
        status=status,
        message=redaction.redact_head(message, keys, runtime_journal.BROWSER_MESSAGE_CHARS),
        output_type=str(body.get('outputType') or '')[:60],
        duration_ms=max(duration, 0.0),
        code=code,
        # dev/136: an empty render is not the same problem as a render that
        # threw, and the harness must not have to match prose to tell them
        # apart. Bounded and free-form: an unknown kind is just a label.
        kind=str(body.get('kind') or '')[:40],
        secrets=keys,
    )
    return '', 204


@bp.route('/nodeRuntime', methods=['GET'])
@require_auth
def read_node_runtime():
    """What this node's last run and last render did (memo dev/138).

    The same records the agents read (``DEC-052``'s journal, split per origin
    by dev/137), so the reason a user sees IN THE NODE and the reason an agent
    is handed cannot differ. Query: ``?dataflowId=…&nodeId=…``.

    Read-only, and an empty answer (never a 404) when the node has no record:
    "nothing recorded" is a normal state, and the node body must not render an
    error because of it. The records are the dataflow's, in its owner's
    store: its owner and the editors she invited read them there, as their
    agents do (``access.agents_role``), and anyone else reads their own
    store's, which holds none of hers. A hosted guest reads their own copy's
    records, once they have a copy (``projects/visitor_copies.py``), and their
    own new dataflow's; another guest's are no record. A run shows a member
    who did not make it what it printed only when they can read every dataset
    it read, and else its status, kind and times (``execution/run_text.py``).
    """
    from utk_curio.backend.app.execution import run_text, runtime_journal
    from utk_curio.backend.app.projects import access, visitor_copies
    from utk_curio.backend.app.projects.models import Project
    from utk_curio.backend.app.projects.services import _owner_user_dir_key, _user_dir_key
    from utk_curio.backend.extensions import db

    node_id = (request.args.get('nodeId') or '').strip()
    dataflow_id = (request.args.get('dataflowId') or '').strip()
    user = getattr(g, 'user', None)
    if not node_id or not dataflow_id:
        return jsonify({'error': "'dataflowId' and 'nodeId' are required"}), 400
    if user is None:
        return jsonify({'error': 'authentication required'}), 401
    project = db.session.get(Project, dataflow_id)
    try:
        dataflow_id = visitor_copies.for_request(user, dataflow_id, make=False)
    except NotFoundError:
        return jsonify({'nodeId': node_id, 'run': None, 'render': None}), 200
    store_key = (
        _owner_user_dir_key(project)
        if project is not None and access.agents_role(user, project) in access.EDIT_ROLES
        else _user_dir_key(user)
    )
    text = run_text.RunText(user, store_key=store_key, dataflow_id=dataflow_id)
    return jsonify({
        'nodeId': node_id,
        'run': text.shown(runtime_journal.read_record(store_key, dataflow_id, node_id)),
        'render': text.shown(runtime_journal.read_render_record(store_key, dataflow_id, node_id)),
    }), 200


@bp.route('/processJavaScriptCode', methods=['POST'])
@require_auth
def process_javascript_code():
    run = node_exec.NodeRun.from_request_json(request.json, started_by=run_starter.of(g.user))
    try:
        return node_exec.for_the_page(node_exec.execute_js_node(g.user, get_current_token(), run))
    except SandboxTransportError as e:
        return jsonify(e.payload), e.status


@bp.route("/starters", methods=["GET"])
def get_starters():
    """Return per-template starter source bodies from every installed package.

    Starters are sourced from each installed package's optional per-template
    ``source`` file and keyed on the canonical package id
    ``<packageId>/<templateId>@<major>``. In the pre-installed ``curio.builtin@1``
    package only Data Loading ships one, so its other nodes open with an empty
    editor; third-party packages may ship a starter per template.
    A model package's template without a ``source`` gets the cell Curio writes
    for its model's type (``packages.application.starters``).

    With ``?dataflowId=``, an editor the dataflow's owner invited gets those of
    her packages it uses too, for the ones their account lacks. Anyone else
    gets their own alone.
    """
    from utk_curio.backend.app.packages.application.starters import generate_package_starters
    from utk_curio.backend.app.projects.services import _user_dir_key
    from utk_curio.backend.app.users.dependencies import get_current_user

    starters: list[dict] = []
    user = get_current_user()
    if user is not None:
        dataflow_id = (request.args.get('dataflowId') or '').strip()
        try:
            starters = generate_package_starters(
                _user_dir_key(user), owners=node_exec.owners_packages_for(user, dataflow_id),
            )
        except Exception:  # noqa: BLE001 - never fail /starters over a bad package
            current_app.logger.exception("Package-starter loader failed; returning empty list")
    return jsonify(starters)


@bp.route("/api/coordinate-systems/<code>", methods=["GET"])
@require_auth
def read_coordinate_system(code):
    """What the page places a layer in the coordinate system *code*, any
    authority's (``EPSG:3435``, ``ESRI:102003``), on the map by
    (``geo_open.authority_crs_on_the_map``): the system's definition, and
    places all over the area it is for, as PROJ puts them on the map. The Map
    Editor's tools ask for a code the page's own list of systems lacks, such
    as a State Plane one, once, and keep the answer. 400 for text that is no
    code as the page reads one (``input_layers.system_code``), 404 for a code
    no layer of the map can be in."""
    from utk_curio.sandbox.reads import geo_open
    from utk_curio.sandbox.util.input_layers import system_code

    if system_code(code) != code:
        return jsonify({"error": "Name a coordinate system by its authority's code, as EPSG:3435 or ESRI:102003."}), 400
    system = geo_open.authority_crs_on_the_map(code)
    if system is None:
        return jsonify({"error": f"{code} names no coordinate system that Curio can place on the map."}), 404
    return jsonify(system)
