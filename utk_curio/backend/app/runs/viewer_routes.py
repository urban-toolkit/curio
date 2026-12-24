"""Flask blueprint for a dashboard viewer's runs (``runs/viewer.py``).

None of these routes needs a sign-in, as the dashboard payload's does not:
whoever can open a dashboard may change its pinned controls. A run is followed
with the token its start answered, sent in ``RUN_TOKEN_HEADER``. Its outputs
are read through the routes below, which name only what the dashboard's kept
outputs hold, and the rasters that reach its cards through an Autark node
(``projects/handed_on_rasters.py``).
"""
from __future__ import annotations

import json

from flask import Blueprint, Response, jsonify, request, stream_with_context

from utk_curio.backend.app.common import sink_keys
from utk_curio.backend.app.execution.sandbox_client import SandboxTransportError
from utk_curio.backend.app.runs import kept, viewer
from utk_curio.backend.app.runs.service import RunError
from utk_curio.common.backend_processes import ROUTE_HEADER

#: What a start says when its page was opened under another sign-in.
OPENED_AS_ANOTHER_MESSAGE = "This page was opened under another sign-in. Load it again to go on."

dashboard_runs_bp = Blueprint("dashboard_runs_api", __name__)
# Every JSON answer without a saved key, a leaf at a time (``sink_keys``).
dashboard_runs_bp.after_request(sink_keys.scrubbed_response)


def _error(exc: RunError):
    return jsonify({"error": str(exc), **exc.extra}), exc.status


def _token():
    return request.headers.get(viewer.RUN_TOKEN_HEADER) or None


def _refuse_a_page_opened_as_another(project_id: str) -> None:
    """Refuse a start whose page was opened under another sign-in than the
    start is sent with: another tab of the browser signed in or out since.

    A page names the dataflow it was opened on in every request
    (``ROUTE_HEADER``): a hosted guest's own copy of *project_id*, made or not
    yet (``visitor_copies.dashboard_copy_id``), and for anyone else
    *project_id*. A start that names another dataflow than its sign-in's page
    would is refused with the code ``viewer.OPENED_AS_ANOTHER``, by which the
    page loads itself again: 409, or, in a process that does not own the
    sign-in's dataflow, the owner guard's 421, with its words as ``process``.
    A start that names none is its sign-in's."""
    from utk_curio.backend.app.collaboration import owner_guard
    from utk_curio.backend.app.projects import visitor_copies

    named = request.headers.get(ROUTE_HEADER)
    own = visitor_copies.dashboard_copy_id(project_id) or project_id
    if not named or named == own:
        return
    try:
        owner_guard.refuse(own, what="a dashboard's run")
    except owner_guard.NotTheOwner as exc:
        raise RunError(
            OPENED_AS_ANOTHER_MESSAGE, exc.code, code=viewer.OPENED_AS_ANOTHER, process=exc.description,
        ) from exc
    raise RunError(OPENED_AS_ANOTHER_MESSAGE, 409, code=viewer.OPENED_AS_ANOTHER)


@dashboard_runs_bp.route("/api/projects/<project_id>/dashboard/runs", methods=["POST"])
def start(project_id: str):
    """``{values: {nodeId: {widget: value}}, browserOutputs?, again?}``: run
    the dashboard with those values, or join the run of them already going.
    202 with the run and its token, or 200 with no run when nothing needs to
    run. ``browserOutputs`` (``{nodeId: path}``) are the page's results of the
    steps a run left to it, under that run's token. ``again`` (``[path]``) are
    the saved outputs its maps were told name a raster that is gone, to be
    made again where that is so (``projects/handed_on_rasters.to_make_again``).
    A start whose page was opened under another sign-in is refused before
    anything of the run is made (:func:`_refuse_a_page_opened_as_another`)."""
    body = request.get_json(silent=True) or {}
    values = body.get("values", {})
    if not isinstance(values, dict):
        return jsonify({"error": "'values' must map node ids to their widgets' values"}), 400
    try:
        _refuse_a_page_opened_as_another(project_id)
        started = viewer.start_viewer_run(
            project_id, values, address=request.remote_addr or "",
            token=_token(), browser_outputs=body.get("browserOutputs"), again=body.get("again"),
        )
    except RunError as exc:
        return _error(exc)
    return jsonify(started), 202 if started["runId"] else 200


@dashboard_runs_bp.route("/api/projects/<project_id>/dashboard/runs/<run_id>/steps/<node_id>", methods=["POST"])
def keep_step(project_id: str, run_id: str, node_id: str):
    """``{value}``: what the page made of *node_id*, a step the run left to
    it. Kept for that page alone; 200 with ``{output, artifactIds}``, 413 past
    ``MAX_TAB_RESULT_BYTES``."""
    if (request.content_length or 0) > viewer.MAX_TAB_RESULT_BYTES:
        mib = viewer.MAX_TAB_RESULT_BYTES // (1024 * 1024)
        return jsonify({"error": f"A page's result of a step may hold at most {mib} MB."}), 413
    body = request.get_json(silent=True) or {}
    try:
        result = viewer.keep_tab_result(project_id, run_id, node_id, _token(), body.get("value"))
    except RunError as exc:
        return _error(exc)
    except SandboxTransportError as exc:
        # The sandbox's status, with its words where the page reads an error.
        return jsonify({"error": exc.payload.get("message") or str(exc)}), exc.status
    return jsonify(result)


@dashboard_runs_bp.route("/api/projects/<project_id>/dashboard/runs/<run_id>/stream", methods=["GET"])
def stream(project_id: str, run_id: str):
    """SSE: the run's events, replayed and then followed while it goes."""
    try:
        events = viewer.follow(project_id, run_id, _token())
    except RunError as exc:
        return _error(exc)

    def _sse():
        for kind, payload in events:
            yield f"event: {kind}\ndata: {json.dumps(payload, default=str)}\n\n"

    return Response(
        stream_with_context(_sse()),
        mimetype="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


def _kept(project_id: str):
    """The kept output a read names, or the error to answer: a hosted guest's
    are those their dashboard's runs kept on their own copy of the dataflow
    (``viewer.dashboard_output``)."""
    try:
        return viewer.dashboard_output(project_id, request.args.get("fileName") or "", _token()), None
    except RunError as exc:
        return None, _error(exc)


def _reader_of(project_id: str, entry) -> str:
    """Who a read of *entry*, an output kept for this dashboard, is made for,
    the account whose run made it: an editor's, or the one a viewer's step
    runs as, as ``viewer.page_reader`` names it for what is kept on *entry*'s
    dataflow."""
    from utk_curio.backend.app.discovery.application.exec_collections import read_account

    editor = kept.editors_key(entry.made_by, entry.private_to)
    return viewer.page_reader(project_id, entry.project_id) if editor is None else read_account(editor)


@dashboard_runs_bp.route("/api/projects/<project_id>/dashboard/outputs/get", methods=["GET"])
def get_output(project_id: str):
    """``/get`` for an artifact a viewer's run made on this dashboard."""
    from utk_curio.backend.app.api.routes import relay_artifact

    entry, error = _kept(project_id)
    return error or relay_artifact(
        request.args["fileName"], entry.session_id,
        account=_reader_of(project_id, entry), owners=kept.read_owners(entry),
    )


@dashboard_runs_bp.route("/api/projects/<project_id>/dashboard/outputs/get-preview", methods=["GET"])
def get_output_preview(project_id: str):
    """``/get-preview`` for an artifact a viewer's run made on this dashboard."""
    from utk_curio.backend.app.api.routes import relay_preview

    entry, error = _kept(project_id)
    return error or relay_preview(
        request.args["fileName"], entry.session_id,
        account=_reader_of(project_id, entry), owners=kept.read_owners(entry),
    )


@dashboard_runs_bp.route("/api/projects/<project_id>/dashboard/outputs/raster", methods=["GET"])
def get_output_raster(project_id: str):
    """``/raster`` for a raster a viewer's run made on this dashboard. For any
    other, a Python node's raster that the output ``namedBy``, which a card of
    this dashboard reads, names on its way to the card
    (``projects/handed_on_rasters.of_a_card``), or ``{error, message}``: the
    code and the reason it is not given."""
    from utk_curio.backend.app.api.routes import relay_raster
    from utk_curio.backend.app.projects import handed_on_rasters, output_reads

    entry, error = _kept(project_id)
    named_by = request.args.get("namedBy")
    if entry is not None or error[1] != 404 or not named_by:
        return error or relay_raster(
            request.args["fileName"], entry.session_id,
            account=_reader_of(project_id, entry), owners=kept.read_owners(entry),
        )
    try:
        _named, output = handed_on_rasters.of_a_card(
            project_id, named_by, request.args["fileName"], request.args.get("part", type=int), token=_token(),
        )
    except handed_on_rasters.NotHandedOn as why:
        return jsonify({"error": why.code, "message": str(why)}), why.status
    read = output_reads.card_read(output)
    return relay_raster(
        output.file_name, read.session, read.saved_path,
        account=output_reads.card_reader(output), owners=read.owners,
    )


@dashboard_runs_bp.route("/api/projects/<project_id>/dashboard/map-tiles", methods=["POST"])
def link_map_tiles(project_id: str):
    """``{fileName, part, namedBy}``: a link to the map tiles of a raster, or
    of a table of a raster collection's files, that a card of this dashboard
    reads, one of the dataflow's saved outputs or what a viewer's run made; or
    of a raster that the output ``namedBy``, which a card reads, names, as
    ``/dashboard/outputs/raster`` gives it (``projects/map_tiles.linked`` says
    what it answers). Its tiles are read at
    ``/api/projects/<id>/map-tiles/<z>/<x>/<y>``, as a canvas's are."""
    from utk_curio.backend.app.projects import map_tiles

    return map_tiles.linked(lambda asked: map_tiles.on_a_dashboard(project_id, asked, token=_token()))


@dashboard_runs_bp.route("/api/projects/<project_id>/dashboard/outputs/output-file", methods=["GET"])
def get_output_file(project_id: str):
    """``/output-file`` for a file a viewer's run wrote on this dashboard: a
    Data Export's, to download."""
    from utk_curio.backend.app.api.routes import relay_output_file

    entry, error = _kept(project_id)
    return error or relay_output_file(request.args["fileName"], entry.session_id)
